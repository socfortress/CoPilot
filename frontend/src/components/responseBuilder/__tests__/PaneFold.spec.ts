/**
 * DE-1: a docked pane's fold control sits in that pane's own header row, never floating over it. ResizablePane
 * provides what folding the pane takes (PANE_FOLD_KEY). The left pane puts PaneFoldButton last in its header: the
 * Build pane's "Add block" row, the Run pane's "Run" row. The right pane puts it last in its tab row, in Build
 * (Block | Playbook) and in Run (Block | Run log) alike; a block's settings (BlockConfig, the Build inspector's Block
 * tab) hold no fold control of their own, and their Close closes the block and never folds the pane. The Run data's
 * block name reads in full; its four tool buttons carry aria-labels; a floating or maximized pane offers no Hide in
 * its header; the folded rail still unfolds. jsdom can't measure rectangles, so the "nothing in a header is
 * absolutely positioned" part is checked on the components' styles. The Apps list's no-customer note keeps its info
 * icon inline with its text.
 */
import type { Component } from "vue"
import type { CatalogApp } from "../catalog"
import type { PaneFold } from "../paneFold"
import type { ShuffleCatalogueResponse } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import BuildPane from "../BuildPane.vue"
import { buildCatalog, NO_SHUFFLE_CUSTOMER } from "../catalog"
import CatalogRow from "../CatalogRow.vue"
import DataPanel from "../DataPanel.vue"
import { PANE_FOLD_KEY } from "../paneFold"
import PaneFoldButton from "../PaneFoldButton.vue"
import ResizablePane from "../ResizablePane.vue"
import RunPane from "../RunPane.vue"
import { categorySources, CUSTOMER, shuffleDefs, shuffleSources } from "./fixtures/shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../PaneResizeHandle.vue", () => ({
	default: defineComponent({ name: "PaneResizeHandle", props: { pane: Object, label: String }, setup: () => () => h("div", { class: "resize-stub" }) })
}))
vi.mock("../AppsBrowser.vue", () => ({
	default: defineComponent({
		name: "AppsBrowser",
		props: { catalog: { type: Object, default: null }, density: String, pick: Boolean, scopeAppId: { type: String, default: null } },
		emits: ["pick", "add"],
		setup: () => () => h("div", { class: "apps-stub" })
	})
}))
vi.mock("../RunInputsPanel.vue", () => ({
	default: defineComponent({ name: "RunInputsPanel", setup: () => () => h("div", { class: "ri-stub" }, "run inputs") })
}))
vi.mock("../BindingField.vue", () => ({
	default: defineComponent({ name: "BindingField", props: { input: Object, node: Object, pickers: Object }, setup: () => () => h("div", { class: "bf-stub" }) })
}))
vi.mock("../ResultViewer.vue", () => ({
	default: defineComponent({ name: "ResultViewer", props: { result: Object, nodeId: String, label: String }, setup: () => () => h("div", { class: "rv-stub" }) })
}))
vi.mock("../PlaybookTab.vue", () => ({
	default: defineComponent({ name: "PlaybookTab", setup: () => () => h("div", { class: "pbtab-stub" }) })
}))
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", props: { variant: String }, setup: () => () => h("div", { class: "dbg-stub" }) })
}))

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

/** What a header puts in its row, then the fold control. */
const BuildHead = defineComponent({
	name: "BuildHead",
	setup: () => () => h("div", { class: "rb-build-head" }, [h("span", {}, "Add block"), h(PaneFoldButton)])
})
const DataHead = defineComponent({
	name: "DataHead",
	setup: () => () => h("div", { class: "rb-data-modehead" }, [h("button", { class: "rb-data-modetab" }, "Block"), h(PaneFoldButton)])
})

function workspace() {
	return { collapse: vi.fn(), expand: vi.fn(), leftOccupied: ref(0) }
}

// ResizablePane's props are the workspace's real handles; a wrapper hands it the parts it reads.
function pane(side: "left" | "right", state: string, ws = workspace()) {
	const label = side === "left" ? "Build" : "Data"
	const content = side === "left" ? BuildHead : DataHead
	const Host = defineComponent({
		setup: () => () =>
			h(
				ResizablePane as Component,
				{ side, state, label, icon: "carbon:add-alt", ws, pane: { effectiveWidth: ref(380) } },
				{ default: () => h(content) }
			)
	})
	return { w: mount(Host), ws }
}

/** What a docked ResizablePane provides; the page names its panes Blocks / Run (left) and Settings / Data (right). */
function provided(label: string, collapse = vi.fn()) {
	const side = label === "Build" || label === "Blocks" || label === "Run" ? "left" : "right"
	return { fold: computed<PaneFold | null>(() => ({ side, label, collapse })), collapse }
}

describe("resizablePane: the fold control lives in the pane's header (DE-1)", () => {
	it("docked Build: last in the header, 'Hide Build', folds the left pane", async () => {
		const { w, ws } = pane("left", "docked")
		const head = w.find(".rb-build-head")
		const fold = head.find(".rb-pane-fold")
		expect(fold.exists()).toBe(true)
		expect(head.element.lastElementChild).toBe(fold.element)
		expect(fold.attributes("aria-label")).toBe("Hide Build")
		expect(fold.attributes("title")).toBe("Hide Build")
		expect(fold.find(".icon-stub").attributes("data-icon")).toBe("carbon:side-panel-close")
		// nothing floats beside the content any more
		const root = w.find(".rb-pane-docked")
		expect(Array.from(root.element.children).some(c => c.classList.contains("rb-pane-fold"))).toBe(false)
		expect(root.classes()).toContain("rb-pane-docked-left")
		await fold.trigger("click")
		expect(ws.collapse).toHaveBeenCalledWith("left")
	})

	it("docked Data: last in its tab row, 'Hide Data', folds the right pane", async () => {
		const { w, ws } = pane("right", "docked")
		const head = w.find(".rb-data-modehead")
		const fold = head.find(".rb-pane-fold")
		expect(head.element.lastElementChild).toBe(fold.element)
		expect(fold.attributes("aria-label")).toBe("Hide Data")
		expect(w.find(".rb-pane-docked").classes()).toContain("rb-pane-docked-right")
		await fold.trigger("click")
		expect(ws.collapse).toHaveBeenCalledWith("right")
	})

	it("a floating pane offers no Hide in its header; the left one closes from its bar, the right one from its own header (no bar)", async () => {
		for (const state of ["overlay", "sheet", "maximized"]) {
			const right = pane("right", state)
			expect(right.w.find(".rb-pane-fold").exists()).toBe(false)
			expect(right.w.find(".rb-float-bar").exists()).toBe(false)
			const { w, ws } = pane("left", state)
			expect(w.find(".rb-pane-fold").exists()).toBe(false)
			const close = w.find(".rb-float-close")
			if (state === "maximized") {
				expect(close.exists()).toBe(false)
				continue
			}
			// the pane's Close names the pane, so it never reads like a block's Close below it
			expect(close.attributes("aria-label")).toBe("Close Build")
			expect(close.attributes("title")).toBe("Close Build")
			await close.trigger("click")
			expect(ws.collapse).toHaveBeenCalledWith("left")
		}
	})

	it("the folded rail still unfolds", async () => {
		const { w, ws } = pane("left", "rail")
		expect(w.find(".rb-pane-fold").exists()).toBe(false)
		await w.find(".rb-rail-icon").trigger("click")
		expect(ws.expand).toHaveBeenCalledWith("left")
	})

	it("without a pane around it, the control renders nothing", () => {
		const w = mount(PaneFoldButton)
		expect(w.find("button").exists()).toBe(false)
	})
})

function buildCtx() {
	return {
		selectedNode: ref(null),
		selectedId: ref<string | null>(null),
		cat: {},
		addAfterLabel: ref(null),
		addEntry: vi.fn(),
		clearAddAfter: vi.fn(),
		openRunInputs: vi.fn(),
		apps: { enterApps: vi.fn() },
		nodes: ref([]),
		runNodes: ref([]),
		alertSummary: ref(null),
		customerCode: ref(""),
		entities: reactive<Record<string, string>>({}),
		ENTITY_TYPES: [],
		runInputsOpen: ref<boolean | null>(null),
		running: ref(false),
		runProgress: ref(null),
		runStatus: ref(null),
		runId: ref(null),
		runAlertId: ref(null),
		summaryButton: ref("idle"),
		summaryButtonLabel: ref("Post summary"),
		summaryPostedHint: ref(""),
		postingSummary: ref(false),
		postSummary: vi.fn(),
		chips: ref([])
	}
}

/** The left pane of each mode, by the name the page gives it. */
const LEFT_PANES = [
	{ name: "Blocks", pane: BuildPane as Component, head: ".rb-build-head", file: "BuildPane.vue" },
	{ name: "Run", pane: RunPane as Component, head: ".rb-run-head", file: "RunPane.vue" }
]

describe("the left pane: Hide ends its header row in both modes (DE-1)", () => {
	it.each(LEFT_PANES)("the $name pane", ({ name, pane: Pane, head: sel }) => {
		const { fold } = provided(name)
		// the Run pane's outcome uses naive's message API, so it needs its provider around it
		const Host = defineComponent({ setup: () => () => h(NMessageProvider, null, { default: () => h(Pane) }) })
		const w = mount(Host, { global: { provide: { [BuilderKey]: buildCtx(), [PANE_FOLD_KEY]: fold } } })
		const head = w.find(sel)
		const last = head.element.lastElementChild
		expect(last?.classList.contains("rb-pane-fold")).toBe(true)
		expect(last?.getAttribute("aria-label")).toBe(`Hide ${name}`)
		expect(w.findAll(".rb-pane-fold")).toHaveLength(1)
	})

	it("the Build pane is the Add block browser alone: one header, whatever is selected", () => {
		const { fold } = provided("Blocks")
		for (const selected of [null, "__start__", "__end__", "s1"]) {
			const c = buildCtx()
			c.selectedId.value = selected
			const w = mount(BuildPane, { global: { provide: { [BuilderKey]: c, [PANE_FOLD_KEY]: fold } } })
			expect(w.findAll(".rb-build-head")).toHaveLength(1)
			expect(w.find(".rb-build-head").text()).toContain("Add block")
			expect(w.find(".rb-cfg-head").exists()).toBe(false)
			expect(w.findAll(".rb-pane-fold")).toHaveLength(1)
		}
	})
})

function defOf(type: string) {
	const d = shuffleDefs().find(x => x.type === type)
	if (!d) throw new Error(`no def ${type}`)
	return d
}

function configCtx() {
	const sources = categorySources({} as Partial<ShuffleCatalogueResponse>, {})
	const node = {
		id: "s1",
		data: {
			def: defOf("shuffle_action_change"),
			bindings: { app_id: "category:EDR", action: "label:Isolate host", credential_id: "", arguments: "{}" },
			params: {},
			result: null,
			name: "",
			foreach: null
		}
	}
	const selected = ref(node)
	const selectedId = ref<string | null>("s1")
	const ctx: Record<string, unknown> = {
		selectedNode: selected,
		selectedId,
		duplicateNode: vi.fn(),
		removeNode: vi.fn(),
		untrustedInputs: () => [],
		promptQuestion: () => "",
		promptOptions: () => [],
		blockNameError: () => "",
		setBlockName: vi.fn(),
		useAutoName: vi.fn(),
		setBlockNotes: vi.fn(),
		BLOCK_NOTES_MAX: 500,
		nodes: computed(() => [selected.value]),
		edges: ref([]),
		customerCode: ref(CUSTOMER),
		runStatus: ref(null),
		cat: { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref<string | null>(CUSTOMER), load: vi.fn() },
		blockRef: (id: string) => id,
		currentArtifact: () => "",
		currentAction: () => "",
		selectedActionDesc: () => "",
		selectedActionParams: () => [],
		selectedArtifactParams: () => [],
		onSelectArtifact: vi.fn(),
		onSelectAction: vi.fn(),
		paramValue: () => "",
		setParam: vi.fn(),
		setActionParam: vi.fn(),
		setLiteral: vi.fn(),
		actionsUnavailableText: ref(""),
		actionCatalog: ref([]),
		actionCatalogLoading: ref(false),
		isSubplaybookInput: () => false,
		playbookOptionsLoading: ref(false),
		currentSubplaybook: () => "",
		subplaybookOptions: ref([]),
		onSelectSubplaybook: vi.fn(),
		subplaybookLabel: () => "",
		setForeachNode: vi.fn(),
		foreachText: () => "",
		outgoingEdges: () => [],
		setEdgeBranch: vi.fn(),
		EDGE_BRANCH_OPTIONS: [],
		removeEdgeById: vi.fn()
	}
	return { ctx, selectedId, node }
}

/** Open the block header's "more" menu (a popover, teleported to the body) and return its Close command. */
async function closeCommand(w: ReturnType<typeof mount>): Promise<HTMLElement> {
	await w.find("[data-test=cfg-more]").trigger("click")
	await flushPromises()
	const all = document.body.querySelectorAll<HTMLElement>("[data-test=cfg-close]")
	const close = all[all.length - 1]
	if (!close) throw new Error("the more menu holds no Close")
	return close
}

describe("blockConfig: the header's menu holds Close, and the header no fold control of its own (DE-1)", () => {
	it("close closes the block and never folds the pane", async () => {
		const { ctx, selectedId } = configCtx()
		const { fold, collapse } = provided("Settings")
		const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx, [PANE_FOLD_KEY]: fold } }, attachTo: document.body })
		await flushPromises()
		const head = w.find(".rb-cfg-head")
		// the pane's Hide is the tab row's, above: a block's settings never draw a second one
		expect(w.find(".rb-pane-fold").exists()).toBe(false)
		// the header's row ends with its actions, the menu last (docked, the header draws no Close of its own)
		const menu = head.find("[data-test=cfg-more]")
		expect(menu.classes()).not.toContain("rb-pane-fold")
		expect(head.element.lastElementChild).toBe(menu.element.closest(".rb-cfg-actions"))
		expect(menu.element.parentElement?.lastElementChild).toBe(menu.element)
		expect(head.find("button[aria-label=Close]").exists()).toBe(false)
		const close = await closeCommand(w)
		close.click()
		await flushPromises()
		expect(selectedId.value).toBeNull()
		expect(collapse).not.toHaveBeenCalled()
		w.unmount()
	})

	it.each(["overlay", "sheet", "maximized"])("where the pane floats (%s) the header also ends with Close, which closes the block", async state => {
		const { ctx, selectedId } = configCtx()
		const { fold, collapse } = provided("Settings")
		const floating = { ...ctx, ws: { rightState: ref(state) } }
		const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: floating, [PANE_FOLD_KEY]: fold } }, attachTo: document.body })
		await flushPromises()
		const head = w.find(".rb-cfg-head")
		const close = head.find("button[aria-label=Close]")
		expect(close.exists()).toBe(true)
		expect(close.classes()).not.toContain("rb-pane-fold")
		// Close ends the header's row
		expect(head.element.lastElementChild).toBe(close.element.closest(".rb-cfg-actions"))
		expect(close.element.parentElement?.lastElementChild).toBe(close.element)
		await close.trigger("click")
		expect(selectedId.value).toBeNull()
		expect(collapse).not.toHaveBeenCalled()
		w.unmount()
	})
})

function dataCtx(labels: Record<string, string> = {}, mode: "build" | "run" = "run") {
	const selectedId = ref<string | null>(null)
	return {
		ctx: {
			nodes: ref([{ id: "decision_1", data: { def: { label: "Decision" }, result: null } }]),
			selectedId,
			selectedNode: ref(null),
			runOrderIds: ref(["decision_1"]),
			nodeLabels: ref(labels),
			ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
			dataTab: ref("results"),
			dataPinnedId: ref<string | null>(null),
			mode: ref(mode),
			setMode: vi.fn(),
			inspectorTab: ref<"block" | "playbook">("block")
		},
		selectedId
	}
}

describe("dataPanel: Hide ends the tab row, the name reads in full (DE-1)", () => {
	it("run, no block selected: Hide Data after the tabs", () => {
		const { ctx } = dataCtx()
		const { fold } = provided("Data")
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctx, [PANE_FOLD_KEY]: fold } } })
		const head = w.find(".rb-data-modehead")
		expect(head.element.lastElementChild?.classList.contains("rb-pane-fold")).toBe(true)
		expect(head.element.lastElementChild?.getAttribute("aria-label")).toBe("Hide Data")
		// the tabs come first, in reading order
		expect(head.element.firstElementChild?.getAttribute("role")).toBe("tab")
		expect(w.findAll(".rb-pane-fold")).toHaveLength(1)
		// with no block the header holds only the stepping: no name, and no second Hide
		expect(w.find(".rb-data-head .rb-data-name").exists()).toBe(false)
		expect(w.find("[data-test=data-empty]").text()).toBe("Select a block to see its results.")
		w.unmount()
	})

	it("build, no block selected: Hide Settings after the tabs", () => {
		const { ctx } = dataCtx({}, "build")
		const { fold } = provided("Settings")
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctx, [PANE_FOLD_KEY]: fold } } })
		const head = w.find(".rb-data-modehead")
		expect(head.element.lastElementChild?.classList.contains("rb-pane-fold")).toBe(true)
		expect(head.element.lastElementChild?.getAttribute("aria-label")).toBe("Hide Settings")
		expect(head.findAll("[role=tab]").map(t => t.text())).toEqual(["Block", "Playbook"])
		expect(w.findAll(".rb-pane-fold")).toHaveLength(1)
		w.unmount()
	})

	it("a 50-character block name reads in full", async () => {
		const name = "Isolate the host and collect its triage artifacts"
		const long = name.padEnd(50, "!")
		expect(long).toHaveLength(50)
		const { ctx, selectedId } = dataCtx({ decision_1: long })
		const { fold } = provided("Data")
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctx, [PANE_FOLD_KEY]: fold } } })
		selectedId.value = "decision_1"
		await flushPromises()
		expect(w.find(".rb-data-name").text()).toBe(long)
		w.unmount()
	})

	it("the four tool buttons carry aria-labels", async () => {
		const { ctx, selectedId } = dataCtx()
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } } })
		selectedId.value = "decision_1"
		await flushPromises()
		const labels = () => w.findAll(".rb-data-btn").map(b => b.attributes("aria-label"))
		expect(labels()).toEqual(["Maximize over the canvas", "Previous block (run order)", "Next block (run order)", "Pin this block"])
		await w.find("button[aria-label=\"Pin this block\"]").trigger("click")
		expect(labels()[3]).toBe("Unpin this block")
		// no provider: no fold control, the titles stay as they were
		expect(w.find(".rb-pane-fold").exists()).toBe(false)
		expect(w.find("button[title=\"Maximize over the canvas\"]").exists()).toBe(true)
		w.unmount()
	})
})

describe("catalogRow: the no-customer note keeps its icon inline with its text (DE-1)", () => {
	function shuffleApp(): CatalogApp {
		const a = buildCatalog(shuffleSources({ customer: null })).apps.find(x => x.id === "shuffle")
		if (!a) throw new Error("no Shuffle app")
		return a
	}

	it("icon and text share one row; the button stays outside it", () => {
		const w = mount(CatalogRow, { props: { row: { kind: "status", key: "s", app: shuffleApp() }, openRunInputs: vi.fn() } })
		const msg = w.find(".rb-cat-status .rb-cat-status-msg")
		expect(msg.exists()).toBe(true)
		const kids = Array.from(msg.element.children)
		expect(kids).toHaveLength(2)
		expect(kids[0].classList.contains("icon-stub")).toBe(true)
		expect(kids[0].getAttribute("data-icon")).toBe("carbon:information")
		expect(kids[1].classList.contains("rb-cat-status-text")).toBe(true)
		expect(msg.find(".rb-cat-status-text").text()).toBe(NO_SHUFFLE_CUSTOMER)
		expect(msg.find("[data-test=cat-open-run-inputs]").exists()).toBe(false)
		expect(w.find(".rb-cat-status [data-test=cat-open-run-inputs]").exists()).toBe(true)
	})
})

// --- the class contract: nothing in a pane header is absolutely positioned -----------------------------------

const DIR = join(__dirname, "..")
function source(file: string): string {
	return readFileSync(join(DIR, file), "utf-8")
}
function styleOf(file: string): string {
	const s = source(file)
	const at = s.indexOf("<style")
	return at < 0 ? "" : s.slice(at)
}
/** The rule block that opens at the first `<selector> {` in a style, nested rules included. */
function ruleBlock(css: string, selector: string): string {
	const open = css.indexOf(`${selector} {`)
	if (open < 0) throw new Error(`no rule for ${selector}`)
	const start = css.indexOf("{", open)
	let depth = 0
	for (let i = start; i < css.length; i++) {
		if (css[i] === "{") depth++
		else if (css[i] === "}" && --depth === 0) return css.slice(open, i + 1)
	}
	throw new Error(`unclosed rule for ${selector}`)
}

/** A style without its generated-content rules (`::before`, `::after`): they draw on an element, they are no control. */
function withoutGenerated(css: string): string {
	return css.replace(/[^{};]*::(?:before|after)[^{]*\{[^{}]*\}/g, "")
}

describe("class contract: pane headers hold no absolutely positioned control (DE-1)", () => {
	it("the fold control has no position of its own", () => {
		expect(styleOf("PaneFoldButton.vue")).not.toMatch(/position\s*:/)
		expect(styleOf("PaneFoldButton.vue")).not.toMatch(/z-index/)
	})

	it("resizablePane no longer floats a fold button", () => {
		// its script may look the header's control up to give it focus back; its markup and style never draw one
		const s = source("ResizablePane.vue")
		const markupAndStyle = s.slice(0, s.indexOf("<script")) + styleOf("ResizablePane.vue")
		for (const gone of ["rb-pane-fold", "rb-fold-left", "rb-fold-right", ":has("]) expect(markupAndStyle).not.toContain(gone)
	})

	it.each([
		["BuildPane.vue", ".rb-build-head"],
		["RunPane.vue", ".rb-run-head"],
		["BlockConfig.vue", ".rb-cfg-head"],
		["BlockConfig.vue", ".rb-cfg-actions"],
		["DataPanel.vue", ".rb-data-head"],
		["DataPanel.vue", ".rb-data-tools"]
	])("%s %s", (file, selector) => {
		expect(ruleBlock(styleOf(file), selector)).not.toMatch(/position\s*:\s*absolute/)
	})

	it("the right pane's tab row positions no control: the active tab's underline is the tab's own border", () => {
		const rule = ruleBlock(styleOf("DataPanel.vue"), ".rb-data-modehead")
		expect(withoutGenerated(rule)).not.toMatch(/position\s*:\s*(absolute|fixed)/)
		// the tabs are the Console's (.rbc-tab): underlined by their bottom border, with no generated content to place
		expect(rule).not.toMatch(/::(?:before|after)/)
		expect(source("DataPanel.vue")).toMatch(/class="rbc-tab rb-data-modetab"/)
		const tab = ruleBlock(readFileSync(join(__dirname, "..", "console.scss"), "utf-8"), ".rbc-tab")
		expect(tab).toMatch(/border-bottom: 2px solid transparent/)
		expect(tab).not.toMatch(/position\s*:/)
	})

	it("each header places the fold control in its markup", () => {
		// one per header: the Build pane's, the Run pane's, and the right pane's tab row in each mode
		expect(source("BuildPane.vue").match(/<PaneFoldButton \/>/g)).toHaveLength(1)
		expect(source("RunPane.vue").match(/<PaneFoldButton \/>/g)).toHaveLength(1)
		expect(source("DataPanel.vue").match(/<PaneFoldButton \/>/g)).toHaveLength(2)
		// a block's settings sit under the right pane's tab row: no fold control of their own
		expect(source("BlockConfig.vue")).not.toContain("PaneFoldButton")
	})
})

// --- review fixes: focus, the real panes inside a ResizablePane, Configure's header --------------------------

/** A ResizablePane whose state the workspace really changes, around the given content. */
function livePane(side: "left" | "right", start: string, content: () => ReturnType<typeof h>, provideCtx: Record<symbol, unknown> = {}) {
	const state = ref(start)
	const ws = {
		collapse: vi.fn(() => {
			state.value = "rail"
		}),
		expand: vi.fn(() => {
			state.value = "docked"
		}),
		leftOccupied: ref(0)
	}
	const label = side === "left" ? "Build" : "Data"
	const Host = defineComponent({
		setup: () => () =>
			h(NMessageProvider, null, {
				default: () =>
					h(
						ResizablePane as Component,
						{ side, state: state.value, label, icon: "carbon:add-alt", ws, pane: { effectiveWidth: ref(380) } },
						{ default: content }
					)
			})
	})
	const w = mount(Host, { attachTo: document.body, global: { provide: provideCtx } })
	return { w, ws, state }
}

describe("resizablePane: focus follows a fold and an unfold (DE-1)", () => {
	it("hide moves focus to the rail's Show, Show moves it back to Hide", async () => {
		const { w, ws } = livePane("left", "docked", () => h(BuildHead))
		const fold = w.find(".rb-pane-fold")
		;(fold.element as HTMLElement).focus()
		await fold.trigger("click")
		await nextTick()
		await nextTick()
		expect(ws.collapse).toHaveBeenCalledWith("left")
		const show = w.find(".rb-rail-icon")
		expect(show.attributes("aria-label")).toBe("Show Build")
		expect(document.activeElement).toBe(show.element)
		await show.trigger("click")
		await nextTick()
		await nextTick()
		expect(ws.expand).toHaveBeenCalledWith("left")
		expect(document.activeElement).toBe(w.find(".rb-pane-fold").element)
		w.unmount()
	})

	it("a pane folded by the workspace on its own never takes focus", async () => {
		const { w, state } = livePane("right", "docked", () => h(DataHead))
		const outside = document.createElement("button")
		document.body.appendChild(outside)
		outside.focus()
		state.value = "rail"
		await nextTick()
		await nextTick()
		expect(document.activeElement).toBe(outside)
		outside.remove()
		w.unmount()
	})
})

describe("the real panes inside a ResizablePane (DE-1)", () => {
	it.each(LEFT_PANES)("the $name pane's header reads Hide Build and folds the left pane", async ({ pane: Pane, head: sel }) => {
		const { w, ws } = livePane("left", "docked", () => h(Pane), { [BuilderKey]: buildCtx() })
		const head = w.find(sel)
		const fold = head.element.lastElementChild
		expect(fold?.classList.contains("rb-pane-fold")).toBe(true)
		expect(fold?.getAttribute("aria-label")).toBe("Hide Build")
		expect(w.findAll(".rb-pane-fold")).toHaveLength(1)
		await head.find(".rb-pane-fold").trigger("click")
		expect(ws.collapse).toHaveBeenCalledWith("left")
		w.unmount()
	})

	it.each(["build", "run"] as const)("the Data pane's tab row reads Hide Data and folds the right pane (%s)", async mode => {
		const { ctx } = dataCtx({}, mode)
		const { w, ws } = livePane("right", "docked", () => h(DataPanel), { [BuilderKey]: ctx })
		const head = w.find(".rb-data-modehead")
		const fold = head.element.lastElementChild
		expect(fold?.classList.contains("rb-pane-fold")).toBe(true)
		expect(fold?.getAttribute("aria-label")).toBe("Hide Data")
		expect(w.findAll(".rb-pane-fold")).toHaveLength(1)
		await head.find(".rb-pane-fold").trigger("click")
		expect(ws.collapse).toHaveBeenCalledWith("right")
		w.unmount()
	})
})

describe("dataPanel (Build): Configure keeps Hide Settings and Close in reach (DE-1)", () => {
	function configurePane() {
		const { ctx, selectedId, node } = configCtx()
		const selectedNode = computed(() => (selectedId.value === "s1" ? node : null))
		const merged = {
			...dataCtx({}, "build").ctx,
			...ctx,
			selectedId,
			selectedNode,
			nodes: computed(() => (selectedNode.value ? [selectedNode.value] : []))
		}
		const { fold, collapse } = provided("Settings")
		const Host = defineComponent({ setup: () => () => h(NMessageProvider, null, { default: () => h(DataPanel) }) })
		const w = mount(Host, { attachTo: document.body, global: { provide: { [BuilderKey]: merged, [PANE_FOLD_KEY]: fold } } })
		return { w, selectedId, collapse }
	}

	it("the block's header is the first row inside the scroller, under the tab row that ends with Hide Settings", async () => {
		const { w } = configurePane()
		await flushPromises()
		const head = w.find(".rb-build-config .rb-cfg-head")
		expect(head.exists()).toBe(true)
		expect(w.find(".rb-build-config .rb-config").element.firstElementChild).toBe(head.element)
		const tabs = w.find(".rb-data-modehead")
		expect(tabs.element.lastElementChild?.getAttribute("aria-label")).toBe("Hide Settings")
		expect(tabs.find("[data-test=\"inspector-tab-block\"]").attributes("aria-selected")).toBe("true")
		// the tab row is outside the scroller, so Hide never scrolls away with the block's settings
		expect(tabs.element.closest(".rb-build-config")).toBeNull()
		expect(w.findAll(".rb-pane-fold")).toHaveLength(1)
		w.unmount()
	})

	it("close returns the pane to the Playbook tab, with Hide Settings still last in the tab row", async () => {
		const { w, selectedId, collapse } = configurePane()
		await flushPromises()
		;(await closeCommand(w)).click()
		await flushPromises()
		expect(selectedId.value).toBeNull()
		expect(collapse).not.toHaveBeenCalled()
		expect(w.find(".rb-cfg-head").exists()).toBe(false)
		const tabs = w.find(".rb-data-modehead")
		expect(tabs.find("[data-test=\"inspector-tab-playbook\"]").attributes("aria-selected")).toBe("true")
		expect(tabs.element.lastElementChild?.getAttribute("aria-label")).toBe("Hide Settings")
		expect(w.findAll(".rb-pane-fold")).toHaveLength(1)
		w.unmount()
	})
})

describe("class contract: the block's header stays in reach and wraps (DE-1)", () => {
	it("outside the scroller (the body scrolls, the header never does) and wrapping, never absolute", () => {
		const style = styleOf("BlockConfig.vue")
		const rule = ruleBlock(style, ".rb-cfg-head")
		expect(rule).toMatch(/flex-wrap\s*:\s*wrap/)
		expect(rule).not.toMatch(/position\s*:\s*(absolute|fixed|sticky)/)
		// the panel is a column that fills the pane: only the body between the header and the footer scrolls
		expect(ruleBlock(style, ".rb-config")).toMatch(/flex-direction\s*:\s*column/)
		expect(ruleBlock(style, ".rb-cfg-body")).toMatch(/overflow-y\s*:\s*auto/)
		expect(ruleBlock(style, ".rb-cfg-actions")).toMatch(/flex-wrap\s*:\s*wrap/)
		expect(ruleBlock(style, ".rb-cfg-id")).toMatch(/flex\s*:\s*1 1 10em/)
	})

	it("the header is the panel's first row, the scrolling body next, the footer (Duplicate, Delete) last", async () => {
		const { ctx } = configCtx()
		const { fold } = provided("Settings")
		const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx, [PANE_FOLD_KEY]: fold } }, attachTo: document.body })
		await flushPromises()
		const rows = Array.from(w.find(".rb-config").element.children).map(el => el.className)
		expect(rows[0]).toContain("rb-cfg-head")
		expect(rows[1]).toContain("rb-cfg-body")
		expect(rows[2]).toContain("rb-cfg-foot")
		const foot = w.find(".rb-cfg-foot")
		expect(foot.findAll("button").map(b => b.attributes("aria-label"))).toEqual(["Duplicate block", "Delete block"])
		w.unmount()
	})
})

// Every class an element under a header carries, then every rule naming that class, in the component's own
// style, the fold control's and the page's: none may position it absolutely.
const PAGE = join(__dirname, "..", "..", "..", "views", "responseBuilder", "ResponseBuilder.vue")
function ownDeclarations(block: string): string {
	let depth = 0
	let out = ""
	for (const ch of block) {
		if (ch === "{") depth++
		else if (ch === "}") depth--
		else if (depth === 1) out += ch
	}
	return out
}
function escapeRe(text: string): string {
	return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
}
function rulesNaming(css: string, cls: string): string[] {
	const out: string[] = []
	const re = new RegExp(`\\.${escapeRe(cls)}(?![\\w-])`, "g")
	for (let m = re.exec(css); m; m = re.exec(css)) {
		const open = css.indexOf("{", m.index)
		if (open < 0) continue
		const between = css.slice(m.index, open)
		if (between.includes(";") || between.includes("}")) continue
		let depth = 0
		for (let i = open; i < css.length; i++) {
			if (css[i] === "{") {
				depth++
				continue
			}
			if (css[i] === "}" && --depth === 0) {
				out.push(ownDeclarations(css.slice(open, i + 1)))
				break
			}
		}
	}
	return out
}
function headerChildClasses(head: Element): string[] {
	const set = new Set<string>()
	for (const el of Array.from(head.querySelectorAll("*"))) el.classList.forEach(c => set.add(c))
	return [...set]
}
const PAGE_STYLE = (() => {
	const s = readFileSync(PAGE, "utf-8")
	const at = s.indexOf("<style")
	return at < 0 ? "" : s.slice(at)
})()
function expectNoneAbsolute(head: Element, styles: string[], opts: { fold?: boolean; generated?: boolean } = {}) {
	const classes = headerChildClasses(head)
	if (opts.fold ?? true) expect(classes).toContain("rb-pane-fold")
	else expect(classes).not.toContain("rb-pane-fold")
	for (const cls of classes) {
		for (const raw of styles) {
			// generated: the header draws generated content (a tab's underline), which is no child of the header
			const css = opts.generated ? withoutGenerated(raw) : raw
			for (const decl of rulesNaming(css, cls)) expect(decl, `.${cls}`).not.toMatch(/position\s*:\s*(absolute|fixed)/)
		}
	}
}

describe("class contract: no rule positions a header's children absolutely (DE-1)", () => {
	it.each(LEFT_PANES)("the $name pane's header", ({ name, pane: Pane, head: sel, file }) => {
		const { fold } = provided(name)
		const Host = defineComponent({ setup: () => () => h(NMessageProvider, null, { default: () => h(Pane) }) })
		const w = mount(Host, { global: { provide: { [BuilderKey]: buildCtx(), [PANE_FOLD_KEY]: fold } } })
		expectNoneAbsolute(w.find(sel).element, [styleOf(file), styleOf("PaneFoldButton.vue"), PAGE_STYLE])
		w.unmount()
	})

	it("blockConfig header", async () => {
		const { ctx } = configCtx()
		const { fold } = provided("Settings")
		const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx, [PANE_FOLD_KEY]: fold } }, attachTo: document.body })
		await flushPromises()
		expectNoneAbsolute(w.find(".rb-cfg-head").element, [styleOf("BlockConfig.vue"), styleOf("DataPanel.vue"), PAGE_STYLE], { fold: false })
		w.unmount()
	})

	it.each(["build", "run"] as const)("dataPanel tab row (%s)", async mode => {
		const { ctx, selectedId } = dataCtx({}, mode)
		const { fold } = provided(mode === "build" ? "Settings" : "Data")
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctx, [PANE_FOLD_KEY]: fold } } })
		if (mode === "run") selectedId.value = "decision_1"
		await flushPromises()
		expectNoneAbsolute(w.find(".rb-data-modehead").element, [styleOf("DataPanel.vue"), styleOf("PaneFoldButton.vue"), PAGE_STYLE], { generated: true })
		w.unmount()
	})

	it("dataPanel block header (Run)", async () => {
		const { ctx, selectedId } = dataCtx()
		const { fold } = provided("Data")
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctx, [PANE_FOLD_KEY]: fold } } })
		selectedId.value = "decision_1"
		await flushPromises()
		expectNoneAbsolute(w.find(".rb-data-head").element, [styleOf("DataPanel.vue"), PAGE_STYLE], { fold: false })
		w.unmount()
	})
})
