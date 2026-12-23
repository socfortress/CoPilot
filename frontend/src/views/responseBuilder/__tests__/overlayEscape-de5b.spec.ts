/**
 * DE-5b through the builder itself (createBuilder): below 1280px a pane opened over the canvas closes on Esc (from the
 * canvas, the pane, a block's settings included, or nothing focused) unless an open select, modal, popconfirm or the
 * datapath picker owns that Esc, and focus goes back to the card or button that opened it. A block's settings are the
 * right pane's Block tab in Build (a double-click), its results the same pane in Run ("View results"), and its decision
 * (Review approval, Answer) the left pane in Run. Only one pane floats at a time: "View results" from the open Run pane
 * lands on the Data pane's Block results, and a decision from the open Data pane lands on the Run pane. At a wide
 * window both panes stay docked: Esc on the canvas does nothing, and Esc in a block's settings leaves the block.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { FlowNode } from "../useBuilder"
import { flushPromises, mount } from "@vue/test-utils"
import { NModal, NSelect } from "naive-ui"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import PlaybookNode from "@/components/responseBuilder/PlaybookNode.vue"
import { resetCatalog } from "@/components/responseBuilder/useCatalog"
import { createBuilder } from "../useBuilder"

/** DOM this file adds (the builder's root, cards, panes, layers), removed after each test. */
const added: HTMLElement[] = []

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	libraryItem: vi.fn(),
	validateGraph: vi.fn(),
	run: vi.fn(),
	runStatus: vi.fn(),
	updateLibrary: vi.fn(),
	saveLibrary: vi.fn(),
	deleteLibrary: vi.fn(),
	alertContext: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const auth = vi.hoisted(() => ({ userName: "ana", canRespond: true, isAdmin: false, $onAction: () => () => {} }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
// PlaybookNode's handles need a Vue Flow around them; the builder only takes MarkerType from the real module
vi.mock("@vue-flow/core", async importOriginal => ({
	...(await importOriginal<typeof import("@vue-flow/core")>()),
	Handle: defineComponent({ name: "Handle", setup: () => () => h("span", { class: "handle-stub" }) })
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i") })
}))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ globalCustomerCodes: { value: [] as string[] } })
}))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({
		options: { value: [] },
		loading: { value: false },
		load: () => Promise.resolve(),
		reload: () => Promise.resolve()
	})
}))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => ui.message,
	useDialog: () => ui.dialog
}))
vi.mock("vue-router", async () => {
	const { reactive: r } = await import("vue")
	const route = r({ query: {} as Record<string, unknown>, params: {}, path: "/response-builder", name: "ResponseBuilder", hash: "" })
	return {
		useRoute: () => route,
		useRouter: () => ({ replace: vi.fn(async () => {}), push: vi.fn(async () => {}), back: vi.fn() }),
		onBeforeRouteLeave: () => {}
	}
})

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
	// a laptop: below the 1280px dock width, so both panes are rails that open over the canvas
	vi.stubGlobal("innerWidth", 1167)
})
// a laptop by default; a test that wants another width stubs it before makeBuilder
beforeEach(() => vi.stubGlobal("innerWidth", 1167))
afterAll(() => vi.unstubAllGlobals())

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null
/** What a test mounts besides the builder (a card, a real select or modal): unmounted after it, even when it failed. */
const mounts: VueWrapper[] = []
function track<T extends VueWrapper>(w: T): T {
	mounts.push(w)
	return w
}

async function makeBuilder(): Promise<Builder> {
	const holder: { b: Builder | null } = { b: null }
	const Host = defineComponent({
		setup() {
			holder.b = createBuilder({ bodyRef: ref(null) })
			return () => h("div", { class: "rb-body" })
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	if (!holder.b) throw new Error("no builder")
	return holder.b
}

function block(id: string, x: number): FlowNode {
	const def = nodeTypesD13().node_types.find(t => t.type === "virustotal_ioc")
	if (!def) throw new Error("no virustotal_ioc type in the fixture")
	return {
		id,
		type: "playbook",
		position: { x, y: 40 },
		data: { def, bindings: { ioc: { entity: "ip" } }, result: { node_id: id, node_type: def.type, status: "ok", summary: "Looked up" }, params: {}, foreach: null, name: `${id}_1`, nameCustom: false }
	}
}

async function withBlocks(): Promise<Builder> {
	const b = await makeBuilder()
	b.nodes.value = [block("n1", 0), block("n2", 400)]
	await flushPromises()
	return b
}

beforeEach(() => {
	resetCatalog()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.validateGraph.mockResolvedValue({ data: { success: true, message: "ok", issues: [] } })
})
afterEach(() => {
	for (const w of mounts.splice(0)) w.unmount()
	wrapper?.unmount()
	wrapper = null
	resetCatalog()
	for (const el of added.splice(0)) el.remove()
})

function make(tag: string, cls: string, parent: HTMLElement | null, attrs: Record<string, string> = {}): HTMLElement {
	const el = document.createElement(tag)
	el.className = cls
	for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v)
	if (parent) {
		parent.appendChild(el)
	} else {
		document.body.appendChild(el)
		added.push(el)
	}
	return el
}

/** The builder's root (`.rb`) with a canvas holding each block's card and its action button. */
function editor(ids: string[]) {
	const root = make("div", "rb", null)
	const canvas = make("div", "rb-canvas", root)
	const cards: Record<string, { node: HTMLElement; act: HTMLElement }> = {}
	for (const id of ids) {
		const node = make("div", "vue-flow__node", canvas, { "data-id": id, "tabindex": "0" })
		const act = make("button", "pb-act", node)
		cards[id] = { node, act }
	}
	return { root, canvas, cards }
}

/**
 * A floating pane (overlay or sheet) with a button inside, as ResizablePane renders it over the canvas: the right pane
 * (`rb-data`: a block's settings in Build, its results in Run) or the left one (`rb-build-pane`: the catalogue in
 * Build; `rb-run-pane`: the run and its decisions in Run).
 */
function floatingPane(root: HTMLElement, inner: "rb-build-pane" | "rb-run-pane" | "rb-data") {
	const float = make("div", "rb-pane rb-pane-float", root)
	const pane = make("div", inner, float)
	return { float, pane, button: make("button", "rb-float-btn", pane) }
}

function press(el: Element, prevent = false): KeyboardEvent {
	const e = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })
	if (prevent) el.addEventListener("keydown", ev => ev.preventDefault(), { once: true })
	el.dispatchEvent(e)
	return e
}

describe("esc closes a floating pane (DE-5b)", () => {
	it("closes the settings pane (right, Build) opened by a double-click, with focus still on the card", async () => {
		const b = await withBlocks()
		const { cards } = editor(["n1", "n2"])
		cards.n1.node.focus()
		b.inspectorTab.value = "playbook"
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.mode.value).toBe("build")
		expect(b.inspectorTab.value).toBe("block")
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.ws.leftState.value).toBe("rail")
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBeNull()
		expect(b.ws.rightState.value).toBe("rail")
		expect(b.selectedId.value).toBe("n1")
		expect(b.mode.value).toBe("build")
		await nextTick()
		expect(document.activeElement).toBe(cards.n1.node)
	})

	it("closes the Data pane opened by View results", async () => {
		const b = await withBlocks()
		const { cards } = editor(["n1"])
		cards.n1.act.focus()
		b.openBlockResults("n1")
		expect(b.mode.value).toBe("run")
		expect(b.ws.rightState.value).toBe("overlay")
		press(cards.n1.act)
		expect(b.ws.overlayOpen.value).toBeNull()
		expect(b.ws.rightState.value).toBe("rail")
		expect(b.mode.value).toBe("run")
	})

	it("one Esc closes the settings pane from inside it (it does not leave the block first)", async () => {
		const b = await withBlocks()
		const { root } = editor(["n1"])
		b.openBlockConfig("n1")
		expect(b.mode.value).toBe("build")
		expect(b.inspectorTab.value).toBe("block")
		expect(b.ws.overlayOpen.value).toBe("right")
		const { button } = floatingPane(root, "rb-data")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		expect(b.selectedId.value).toBe("n1")
	})

	it("closes the Run pane (left) a card's Review approval / Answer opened, and focus goes back to the card", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1"])
		cards.n1.node.focus()
		b.openBlockDecision("n1")
		expect(b.mode.value).toBe("run")
		expect(b.ws.overlayOpen.value).toBe("left")
		expect(b.ws.rightState.value).toBe("rail")
		const { button } = floatingPane(root, "rb-run-pane")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		expect(b.ws.leftState.value).toBe("rail")
		expect(b.selectedId.value).toBe("n1")
		expect(b.mode.value).toBe("run")
		await nextTick()
		expect(document.activeElement).toBe(cards.n1.node)
	})

	it("closes the Run pane (left) a double-click on Start opened", async () => {
		const b = await withBlocks()
		const { root } = editor(["n1"])
		b.onNodeDoubleClick({ node: { id: b.START_ID } })
		expect(b.mode.value).toBe("run")
		expect(b.ws.overlayOpen.value).toBe("left")
		const { button } = floatingPane(root, "rb-run-pane")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		expect(b.ws.leftState.value).toBe("rail")
	})

	it("closes with nothing focused", async () => {
		const b = await withBlocks()
		editor(["n1"])
		b.openBlockResults("n1")
		const active = document.activeElement
		if (active instanceof HTMLElement) active.blur()
		press(document.body)
		expect(b.ws.overlayOpen.value).toBeNull()
	})

	it("closes a sheet too (a phone-width window)", async () => {
		vi.stubGlobal("innerWidth", 600)
		const b = await withBlocks()
		const { cards } = editor(["n1"])
		expect(b.ws.mode.value).toBe("sheet")
		b.openBlockResults("n1")
		expect(b.ws.rightState.value).toBe("sheet")
		cards.n1.node.focus()
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBeNull()
	})
})

describe("an Esc that belongs to something else never closes the pane (DE-5b)", () => {
	it("an open select (focus on its selection) keeps the pane open", async () => {
		const b = await withBlocks()
		const { root } = editor(["n1"])
		b.openBlockConfig("n1")
		const { pane } = floatingPane(root, "rb-data")
		const selection = make("div", "n-base-selection", pane, { tabindex: "0" })
		selection.focus()
		press(selection)
		expect(b.ws.overlayOpen.value).toBe("right")
	})

	it("focus inside a modal keeps the pane open", async () => {
		const b = await withBlocks()
		editor(["n1"])
		b.openBlockConfig("n1")
		const modal = make("div", "n-modal-container", null)
		const btn = make("button", "", modal)
		btn.focus()
		press(btn)
		expect(b.ws.overlayOpen.value).toBe("right")
	})

	for (const cls of ["n-popover n-popconfirm", "n-base-select-menu", "n-modal", "n-dropdown-menu"]) {
		it(`an open layer (${cls}) keeps the pane open while focus is on the card; once it closes, Esc closes the pane`, async () => {
			const b = await withBlocks()
			const { cards } = editor(["n1"])
			cards.n1.node.focus()
			b.onNodeDoubleClick({ node: { id: "n1" } })
			const layer = make("div", cls, null)
			press(cards.n1.node)
			expect(b.ws.overlayOpen.value).toBe("right")
			layer.remove()
			press(cards.n1.node)
			expect(b.ws.overlayOpen.value).toBeNull()
		})
	}

	it("an open layer keeps the Run pane (a decision's popconfirm) open too; once it closes, Esc closes the pane", async () => {
		const b = await withBlocks()
		const { cards } = editor(["n1"])
		cards.n1.node.focus()
		b.openBlockDecision("n1")
		const layer = make("div", "n-popover n-popconfirm", null)
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBe("left")
		layer.remove()
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBeNull()
	})

	it("a select menu left mounted but hidden (it closed earlier) does not keep the pane open", async () => {
		const b = await withBlocks()
		const { cards } = editor(["n1"])
		cards.n1.node.focus()
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.ws.overlayOpen.value).toBe("right")
		const wrap = make("div", "v-binder-follower-content", null)
		wrap.style.display = "none"
		make("div", "n-base-select-menu", wrap)
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBeNull()
	})

	it("focus inside the datapath picker keeps the pane open; a picker left open with focus elsewhere does not", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1"])
		b.openBlockConfig("n1")
		const { pane } = floatingPane(root, "rb-data")
		const picker = make("div", "rb-dp", pane, { tabindex: "-1" })
		const search = make("input", "rb-dp-search-input", picker)
		search.focus()
		press(search)
		expect(b.ws.overlayOpen.value).toBe("right")
		cards.n1.node.focus()
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBeNull()
	})

	it("a native select in the pane keeps the pane open", async () => {
		const b = await withBlocks()
		const { root } = editor(["n1"])
		b.openBlockConfig("n1")
		const { pane } = floatingPane(root, "rb-data")
		const sel = make("select", "", pane)
		make("option", "", sel)
		sel.focus()
		press(sel)
		expect(b.ws.overlayOpen.value).toBe("right")
	})

	it("an Esc a handler already took keeps the pane open", async () => {
		const b = await withBlocks()
		const { cards } = editor(["n1"])
		b.openBlockConfig("n1")
		cards.n1.node.focus()
		const e = press(cards.n1.node, true)
		expect(e.defaultPrevented).toBe(true)
		expect(b.ws.overlayOpen.value).toBe("right")
	})

	it("focus outside the builder (the CoPilot sidebar) keeps the pane open", async () => {
		const b = await withBlocks()
		editor(["n1"])
		b.openBlockConfig("n1")
		const outside = make("button", "sidebar-item", null)
		outside.focus()
		press(outside)
		expect(b.ws.overlayOpen.value).toBe("right")
	})
})

describe("a plain field of the floating pane (DE-5b)", () => {
	it("one Esc from a settings text field closes the pane, and focus goes back to the card", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1"])
		const { pane } = floatingPane(root, "rb-data")
		for (const tag of ["input", "textarea"]) {
			cards.n1.node.focus()
			b.onNodeDoubleClick({ node: { id: "n1" } })
			expect(b.ws.overlayOpen.value).toBe("right")
			const field = make(tag, "", pane)
			field.focus()
			press(field)
			expect(b.ws.overlayOpen.value, tag).toBeNull()
			expect(b.selectedId.value).toBe("n1")
			await nextTick()
			expect(document.activeElement, tag).toBe(cards.n1.node)
		}
	})

	it("a docked field keeps Esc at a wide window: the block stays selected, its settings open", async () => {
		vi.stubGlobal("innerWidth", 1600)
		const b = await withBlocks()
		const { root } = editor(["n1"])
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.mode.value).toBe("build")
		const pane = make("div", "rb-data", make("div", "rb-pane rb-pane-docked", root))
		const field = make("input", "", pane)
		field.focus()
		press(field)
		expect(b.selectedId.value).toBe("n1")
		expect(document.activeElement).toBe(field)
	})
})

describe("real Naive layers (DE-5b)", () => {
	// jsdom has no Element.scrollTo, which Naive's select menu calls when it opens
	const hadScrollTo = "scrollTo" in Element.prototype
	beforeAll(() => {
		if (!hadScrollTo) Object.defineProperty(Element.prototype, "scrollTo", { value() {}, configurable: true, writable: true })
	})
	afterAll(() => {
		if (!hadScrollTo) Reflect.deleteProperty(Element.prototype, "scrollTo")
	})
	it("a real select opened then closed leaves its menu mounted and hidden, and Esc still closes the pane", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1"])
		cards.n1.node.focus()
		b.onNodeDoubleClick({ node: { id: "n1" } })
		const { pane } = floatingPane(root, "rb-data")
		const show = ref(true)
		const Sel = defineComponent({
			setup: () => () => h(NSelect, { show: show.value, options: [{ label: "One", value: "one" }], value: null })
		})
		const sel = track(mount(Sel, { attachTo: pane }))
		await flushPromises()
		expect(document.querySelector(".n-base-select-menu")).not.toBeNull()
		// open: the menu owns Esc
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBe("right")
		show.value = false
		await flushPromises()
		// still in the DOM (displayDirective "show"), hidden: it owns nothing now
		expect(document.querySelector(".n-base-select-menu")).not.toBeNull()
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBeNull()
		sel.unmount()
	})

	it("a real open modal keeps the pane open", async () => {
		const b = await withBlocks()
		const { cards } = editor(["n1"])
		cards.n1.node.focus()
		b.onNodeDoubleClick({ node: { id: "n1" } })
		const M = defineComponent({ setup: () => () => h(NModal, { show: true, preset: "card", title: "A modal" }, { default: () => "Body" }) })
		const modal = track(mount(M, { attachTo: document.body }))
		await flushPromises()
		expect(document.querySelector(".n-modal")).not.toBeNull()
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBe("right")
		modal.unmount()
		await flushPromises()
		press(cards.n1.node)
		expect(b.ws.overlayOpen.value).toBeNull()
	})
})

describe("focus returns to what opened the pane (DE-5b)", () => {
	it("goes back to the card's View results button", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1"])
		cards.n1.act.focus()
		b.openBlockResults("n1")
		const { button } = floatingPane(root, "rb-data")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		await nextTick()
		expect(document.activeElement).toBe(cards.n1.act)
	})

	it("goes back to the card's Review approval / Answer button (the Run pane)", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1"])
		cards.n1.act.focus()
		b.openBlockDecision("n1")
		const { button } = floatingPane(root, "rb-run-pane")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		await nextTick()
		expect(document.activeElement).toBe(cards.n1.act)
	})

	it("falls back to the card when the button has gone", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1"])
		cards.n1.act.focus()
		b.openBlockResults("n1")
		cards.n1.act.remove()
		const { button } = floatingPane(root, "rb-data")
		button.focus()
		press(button)
		await nextTick()
		expect(document.activeElement).toBe(cards.n1.node)
	})

	it("goes to the pane's rail icon when the pane was opened from its rail", async () => {
		const b = await withBlocks()
		const { root } = editor(["n1"])
		const rail = make("div", "rb-pane rb-rail rb-rail-left", root)
		const icon = make("button", "rb-rail-icon", rail)
		b.ws.expand("left")
		expect(b.ws.overlayOpen.value).toBe("left")
		const { button } = floatingPane(root, "rb-build-pane")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		await nextTick()
		expect(document.activeElement).toBe(icon)
	})

	it("leaves focus on another card it already moved to", async () => {
		const b = await withBlocks()
		const { cards } = editor(["n1", "n2"])
		cards.n1.act.focus()
		b.openBlockResults("n1")
		cards.n2.node.focus()
		press(cards.n2.node)
		expect(b.ws.overlayOpen.value).toBeNull()
		await nextTick()
		expect(document.activeElement).toBe(cards.n2.node)
	})

	const SIDES = [
		{ side: "right", what: "the settings pane", inner: "rb-data", open: (b: Builder) => b.openBlockConfig("n1") },
		{ side: "left", what: "the Run pane (a decision)", inner: "rb-run-pane", open: (b: Builder) => b.openBlockDecision("n1") }
	] as const
	for (const s of SIDES) {
		it(`${s.what} closed by its X forgets its opener: a later rail-opened pane returns focus to the rail`, async () => {
			const b = await withBlocks()
			const { root, cards } = editor(["n1"])
			const rail = make("div", `rb-pane rb-rail rb-rail-${s.side}`, root)
			const icon = make("button", "rb-rail-icon", rail)
			cards.n1.act.focus()
			s.open(b)
			expect(b.ws.overlayOpen.value).toBe(s.side)
			b.ws.collapse(s.side)
			await nextTick()
			b.ws.expand(s.side)
			await nextTick()
			const { button } = floatingPane(root, s.inner)
			button.focus()
			press(button)
			expect(b.ws.overlayOpen.value).toBeNull()
			await nextTick()
			expect(document.activeElement).toBe(icon)
		})
	}
})

describe("focus after the pane moved to another block (DE-5b)", () => {
	it("goes to the block the pane shows now, not the one that first opened it", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1", "n2"])
		cards.n1.act.focus()
		b.onNodeDoubleClick({ node: { id: "n1" } })
		// a single click on another card: the pane stays open and now configures n2
		b.selectedId.value = "n2"
		const { button } = floatingPane(root, "rb-data")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		await nextTick()
		expect(document.activeElement).toBe(cards.n2.node)
	})
})

describe("one floating pane at a time (DE-5b)", () => {
	it("view results from a block's open settings turns the same (right) pane to Run, on that block's results", async () => {
		const b = await withBlocks()
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.mode.value).toBe("build")
		b.dataPinnedId.value = "n2"
		b.dataTab.value = "logs"
		b.openBlockResults("n1")
		expect(b.mode.value).toBe("run")
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.ws.leftState.value).toBe("rail")
		expect(b.ws.rightState.value).toBe("overlay")
		expect(b.dataTab.value).toBe("results")
		expect(b.dataPinnedId.value).toBeNull()
		expect(b.selectedId.value).toBe("n1")
	})

	it("view results from the open Run pane (a decision) closes it and opens the Data pane on that block's results", async () => {
		const b = await withBlocks()
		b.openBlockDecision("n1")
		expect(b.ws.overlayOpen.value).toBe("left")
		b.dataPinnedId.value = "n2"
		b.dataTab.value = "logs"
		b.openBlockResults("n1")
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.ws.leftState.value).toBe("rail")
		expect(b.ws.rightState.value).toBe("overlay")
		expect(b.dataTab.value).toBe("results")
		expect(b.dataPinnedId.value).toBeNull()
		expect(b.selectedId.value).toBe("n1")
		expect(b.mode.value).toBe("run")
	})

	it("review approval / Answer from an open Data pane closes it and opens the Run pane", async () => {
		const b = await withBlocks()
		b.openBlockResults("n2")
		expect(b.ws.overlayOpen.value).toBe("right")
		const before = b.configureRequest.value
		b.openBlockDecision("n1")
		expect(b.ws.overlayOpen.value).toBe("left")
		expect(b.ws.rightState.value).toBe("rail")
		expect(b.mode.value).toBe("run")
		expect(b.selectedId.value).toBe("n1")
		// a decision is answered, nothing is configured
		expect(b.configureRequest.value).toBe(before)
	})

	it("a double-click from the open catalogue (left, Build) closes it and opens the block's settings (right)", async () => {
		const b = await withBlocks()
		b.ws.expand("left")
		expect(b.ws.overlayOpen.value).toBe("left")
		const before = b.configureRequest.value
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.ws.leftState.value).toBe("rail")
		expect(b.mode.value).toBe("build")
		expect(b.inspectorTab.value).toBe("block")
		expect(b.configureRequest.value).toBe(before + 1)
		expect(b.selectedId.value).toBe("n1")
	})

	it("a double-click in Run, the Data pane open on another block, moves it to that block's results: nothing is configured", async () => {
		const b = await withBlocks()
		b.openBlockResults("n2")
		expect(b.ws.overlayOpen.value).toBe("right")
		b.dataTab.value = "logs"
		const before = b.configureRequest.value
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.mode.value).toBe("run")
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.ws.leftState.value).toBe("rail")
		expect(b.dataTab.value).toBe("results")
		expect(b.configureRequest.value).toBe(before)
		expect(b.selectedId.value).toBe("n1")
	})

	it("back in Build, a double-click with the Data pane open shows the block's settings in it", async () => {
		const b = await withBlocks()
		b.openBlockResults("n2")
		expect(b.ws.overlayOpen.value).toBe("right")
		b.setMode("build")
		b.inspectorTab.value = "playbook"
		const before = b.configureRequest.value
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.mode.value).toBe("build")
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.inspectorTab.value).toBe("block")
		expect(b.configureRequest.value).toBe(before + 1)
		expect(b.selectedId.value).toBe("n1")
	})

	it("settings then results: Esc returns focus to the View results that opened the Data pane", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1", "n2"])
		cards.n1.node.focus()
		b.onNodeDoubleClick({ node: { id: "n1" } })
		cards.n2.act.focus()
		b.openBlockResults("n2")
		await nextTick()
		const { button } = floatingPane(root, "rb-data")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		await nextTick()
		expect(document.activeElement).toBe(cards.n2.act)
	})

	it("a decision then results: Esc returns focus to the View results that opened the Data pane", async () => {
		const b = await withBlocks()
		const { root, cards } = editor(["n1", "n2"])
		cards.n1.act.focus()
		b.openBlockDecision("n1")
		cards.n2.act.focus()
		b.openBlockResults("n2")
		await nextTick()
		const { button } = floatingPane(root, "rb-data")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		await nextTick()
		expect(document.activeElement).toBe(cards.n2.act)
	})
})

describe("the card's own button, clicked (DE-5b)", () => {
	/** The real PlaybookNode in a Vue Flow node wrapper, its two actions wired to the builder as ResponseBuilder.vue does. */
	function cardFor(b: Builder, id: string, parent: HTMLElement) {
		const data = b.nodes.value.find(n => n.id === id)?.data
		if (!data) throw new Error(`no block ${id}`)
		const Card = defineComponent({
			setup: () => () =>
				h("div", { "class": "vue-flow__node", "data-id": id, "tabindex": "0" }, [
					h(PlaybookNode, { id, data, onViewResults: b.openBlockResults, onOpenConfig: b.openBlockDecision })
				])
		})
		return track(mount(Card, { attachTo: parent }))
	}

	it("view results clicked with the block's settings open lands on the Data pane's Block results; Esc gives focus back to it", async () => {
		const b = await withBlocks()
		const { root, canvas } = editor([])
		const card = cardFor(b, "n1", canvas)
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.mode.value).toBe("build")
		b.dataTab.value = "logs"
		const btn = card.get("[data-test=pb-act-results]")
		const el = btn.element
		if (!(el instanceof HTMLButtonElement)) throw new TypeError("not a button")
		el.focus()
		await btn.trigger("click")
		expect(b.mode.value).toBe("run")
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.ws.leftState.value).toBe("rail")
		expect(b.dataTab.value).toBe("results")
		expect(b.dataPinnedId.value).toBeNull()
		expect(b.selectedId.value).toBe("n1")
		const { button } = floatingPane(root, "rb-data")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		await nextTick()
		expect(document.activeElement).toBe(el)
		card.unmount()
	})

	it("review approval clicked with the Data pane open lands on the Run pane, where it is decided; Esc gives focus back to it", async () => {
		const b = await withBlocks()
		const waiting = block("n1", 0)
		waiting.data.result = { node_id: "n1", node_type: waiting.data.def.type, status: "awaiting_approval", summary: "Waiting for an approval" }
		b.nodes.value = [waiting, block("n2", 400)]
		await flushPromises()
		const { root, canvas } = editor([])
		const card = cardFor(b, "n1", canvas)
		b.openBlockResults("n2")
		expect(b.ws.overlayOpen.value).toBe("right")
		const before = b.configureRequest.value
		const btn = card.get("[data-test=pb-act-review]")
		const el = btn.element
		if (!(el instanceof HTMLButtonElement)) throw new TypeError("not a button")
		el.focus()
		await btn.trigger("click")
		expect(b.mode.value).toBe("run")
		expect(b.ws.overlayOpen.value).toBe("left")
		expect(b.ws.rightState.value).toBe("rail")
		expect(b.selectedId.value).toBe("n1")
		expect(b.configureRequest.value).toBe(before)
		const { button } = floatingPane(root, "rb-run-pane")
		button.focus()
		press(button)
		expect(b.ws.overlayOpen.value).toBeNull()
		await nextTick()
		expect(document.activeElement).toBe(el)
		card.unmount()
	})
})

describe("a wide window is unchanged (DE-5b)", () => {
	it("keeps both panes docked: nothing floats, Esc on the canvas does nothing; Esc in a block's settings (Build) leaves the block", async () => {
		vi.stubGlobal("innerWidth", 1600)
		const b = await withBlocks()
		const { root, cards } = editor(["n1"])
		expect(b.ws.mode.value).toBe("docked")
		b.openBlockResults("n1")
		b.openBlockDecision("n1")
		b.setMode("build")
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.mode.value).toBe("build")
		expect(b.ws.overlayOpen.value).toBeNull()
		const left = b.ws.leftCollapsed.value
		const right = b.ws.rightCollapsed.value
		cards.n1.node.focus()
		press(cards.n1.node)
		expect(b.ws.leftCollapsed.value).toBe(left)
		expect(b.ws.rightCollapsed.value).toBe(right)
		expect(b.selectedId.value).toBe("n1")
		await nextTick()
		expect(document.activeElement).toBe(cards.n1.node)
		// focus in the docked right pane on the block's settings: Esc leaves the block (no selection), as Configure went back to Add
		const pane = make("div", "rb-data", root)
		const btn = make("button", "", pane)
		btn.focus()
		press(btn)
		expect(b.selectedId.value).toBeNull()
		expect(b.ws.leftCollapsed.value).toBe(left)
		expect(b.ws.rightCollapsed.value).toBe(right)
		await nextTick()
		expect(document.activeElement).toBe(btn)
	})

	it("in Run, Esc in the docked Data pane keeps the block: its results stay", async () => {
		vi.stubGlobal("innerWidth", 1600)
		const b = await withBlocks()
		const { root } = editor(["n1"])
		b.openBlockResults("n1")
		expect(b.mode.value).toBe("run")
		expect(b.ws.overlayOpen.value).toBeNull()
		const left = b.ws.leftCollapsed.value
		const right = b.ws.rightCollapsed.value
		const btn = make("button", "", make("div", "rb-data", root))
		btn.focus()
		press(btn)
		expect(b.selectedId.value).toBe("n1")
		expect(b.ws.leftCollapsed.value).toBe(left)
		expect(b.ws.rightCollapsed.value).toBe(right)
		expect(document.activeElement).toBe(btn)
	})

	it("in Run, Esc in the docked Run pane leaves the block whose decision it shows, as Configure went back to Add", async () => {
		vi.stubGlobal("innerWidth", 1600)
		const b = await withBlocks()
		const { root } = editor(["n1"])
		b.openBlockDecision("n1")
		expect(b.mode.value).toBe("run")
		expect(b.selectedId.value).toBe("n1")
		expect(b.ws.overlayOpen.value).toBeNull()
		const left = b.ws.leftCollapsed.value
		const btn = make("button", "", make("div", "rb-run-pane", root))
		btn.focus()
		press(btn)
		expect(b.selectedId.value).toBeNull()
		// the pane itself stays: only a floating pane closes on Esc
		expect(b.ws.leftCollapsed.value).toBe(left)
		expect(b.mode.value).toBe("run")
	})
})
