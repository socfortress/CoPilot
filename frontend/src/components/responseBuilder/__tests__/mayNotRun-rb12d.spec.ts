/**
 * RB-12D: "may not run". A block whose type /node-types reports `available: false` (or that a `block_unavailable`
 * validate warning names) carries a badge with the server's reason as text, on the canvas card and in Configure; a library
 * row says which of its block types may not run from its `unavailable_types` (null = unknown, never "all available";
 * [] = all available, both silent), outside the row's role=button load control.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { NodeIssueMark, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import LibraryPanel from "../LibraryPanel.vue"
import { blockMayNotRun, libraryMayNotRun, MAY_NOT_RUN_WORD, UNAVAILABLE_FALLBACK } from "../mayNotRun"
import PlaybookNode from "../PlaybookNode.vue"
import { ENTRY, openEntry, openPreview, PreviewStub } from "./libraryPage"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String }, setup: () => () => h("span") }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("../AppsBrowser.vue", () => ({ default: defineComponent({ name: "AppsBrowser", setup: () => () => h("div") }) }))
vi.mock("../BindingField.vue", () => ({ default: defineComponent({ name: "BindingField", props: { input: Object, node: Object, pickers: Object }, setup: () => () => h("div") }) }))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeEach(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterEach(() => vi.unstubAllGlobals())

const REASON = "Velociraptor isn't configured on this deployment <b>x</b>"

function def(over: Partial<PlaybookNodeType> = {}): PlaybookNodeType {
	return {
		type: "velociraptor_command",
		label: "Run a command",
		category: "response",
		description: "",
		inputs: [],
		required_scopes: [],
		output_kind: "result",
		risk: "change",
		...over
	}
}

function mark(items: NodeIssueMark["items"]): NodeIssueMark {
	return { severity: "warning", items }
}
const UNAVAIL_ITEM = { code: "block_unavailable", message: "Run a command may not run on this deployment: Velociraptor isn't configured.", input: null, inputLabel: null, inner: null }

describe("blockMayNotRun (RB-12D)", () => {
	it("says the type's reason, or the fallback, when available is false", () => {
		expect(blockMayNotRun(def({ available: false, unavailable_reason: REASON }), null)).toEqual([REASON])
		expect(blockMayNotRun(def({ available: false, unavailable_reason: null }), null)).toEqual([UNAVAILABLE_FALLBACK])
	})

	it("says nothing for available null (not checked) or true, without a warning", () => {
		expect(blockMayNotRun(def({ available: null }), null)).toBeNull()
		expect(blockMayNotRun(def({ available: true }), mark([{ ...UNAVAIL_ITEM, code: "missing_input" }]))).toBeNull()
		expect(blockMayNotRun(def(), undefined)).toBeNull()
	})

	it("adds every block_unavailable warning on the mark, an inner block's prefixed, each once", () => {
		const m = mark([UNAVAIL_ITEM, UNAVAIL_ITEM, { ...UNAVAIL_ITEM, inner: "enrich/cmd" }])
		expect(blockMayNotRun(def({ available: null }), m)).toEqual([UNAVAIL_ITEM.message, `Inside enrich/cmd: ${UNAVAIL_ITEM.message}`])
		expect(blockMayNotRun(def({ available: false, unavailable_reason: UNAVAIL_ITEM.message }), mark([UNAVAIL_ITEM]))).toEqual([UNAVAIL_ITEM.message])
	})
})

describe("blockMayNotRun with the data Validate really sends (RB-12D)", () => {
	// /node-types' reason and the block's own warning (validate.py BLOCK_UNAVAILABLE_TEXT, built from the same reason)
	const REAL_REASON = "Velociraptor connector is not configured"
	const REAL_WARNING = { ...UNAVAIL_ITEM, message: `Run a command may not run on this deployment: ${REAL_REASON}.` }

	it("says the reason once on an unavailable block Validate also warned about", () => {
		expect(blockMayNotRun(def({ available: false, unavailable_reason: REAL_REASON }), mark([REAL_WARNING]))).toEqual([REAL_REASON])
	})

	it("still adds a sub-playbook's inner block, prefixed, and the block's own warning when the type says nothing", () => {
		const inner = { ...REAL_WARNING, inner: "enrich/cmd" }
		expect(blockMayNotRun(def({ available: false, unavailable_reason: REAL_REASON }), mark([REAL_WARNING, inner]))).toEqual([
			REAL_REASON,
			`Inside enrich/cmd: ${REAL_WARNING.message}`
		])
		expect(blockMayNotRun(def({ available: null }), mark([REAL_WARNING]))).toEqual([REAL_WARNING.message])
	})

	it("the card shows the reason once", () => {
		const w = mount(PlaybookNode, {
			props: { id: "n1", data: { def: def({ available: false, unavailable_reason: REAL_REASON }), bindings: {}, result: null }, issue: mark([REAL_WARNING]), zoom: 1 }
		})
		const text = w.find('[data-test="pb-may-not-run"]').text()
		expect(text.split(REAL_REASON)).toHaveLength(2)
		expect(text).not.toContain("may not run on this deployment")
		w.unmount()
	})
})

describe("libraryMayNotRun (RB-12D)", () => {
	const types = [def({ available: false, unavailable_reason: REASON })]
	it("null, absent and non-lists are unknown; [] is all available", () => {
		expect(libraryMayNotRun({ unavailable_types: null }, types)).toEqual({ state: "unknown" })
		expect(libraryMayNotRun({}, types)).toEqual({ state: "unknown" })
		expect(libraryMayNotRun({ unavailable_types: "x" as never }, types)).toEqual({ state: "unknown" })
		expect(libraryMayNotRun({ unavailable_types: [] }, types)).toEqual({ state: "ok" })
	})

	it("names each type with its label and reason from /node-types, an unknown one by name with the fallback", () => {
		expect(libraryMayNotRun({ unavailable_types: ["velociraptor_command", "velociraptor_command", "opencti_lookup"] }, types)).toEqual({
			state: "some",
			rows: [
				{ type: "velociraptor_command", label: "Run a command", reason: REASON },
				{ type: "opencti_lookup", label: "opencti_lookup", reason: UNAVAILABLE_FALLBACK }
			]
		})
	})
})

describe("the canvas card's badge (RB-12D)", () => {
	function card(d: PlaybookNodeType, issue: NodeIssueMark | null = null, zoom = 1) {
		return mount(PlaybookNode, { props: { id: "n1", data: { def: d, bindings: {}, result: null }, issue, zoom } })
	}

	it("shows the word and the full reason as text", () => {
		const w = card(def({ available: false, unavailable_reason: REASON }))
		const badge = w.find('[data-test="pb-may-not-run"]')
		expect(badge.text()).toContain(MAY_NOT_RUN_WORD)
		expect(badge.text()).toContain(REASON)
		expect(badge.find("b").exists()).toBe(false)
	})

	it("shows a block_unavailable warning even when the type says nothing", () => {
		const w = card(def({ available: null }), mark([UNAVAIL_ITEM]))
		expect(w.find('[data-test="pb-may-not-run"]').text()).toContain(UNAVAIL_ITEM.message)
	})

	it("shows nothing for an available or unchecked type", () => {
		expect(card(def({ available: true })).find('[data-test="pb-may-not-run"]').exists()).toBe(false)
		expect(card(def({ available: null })).find('[data-test="pb-may-not-run"]').exists()).toBe(false)
	})

	it("in the overview, a compact badge with the reasons in its title", () => {
		const w = card(def({ available: false, unavailable_reason: REASON }), null, 0.3)
		const badge = w.find('[data-test="pb-may-not-run"]')
		expect(badge.text()).toBe(MAY_NOT_RUN_WORD)
		expect(badge.attributes("title")).toContain(REASON)
	})
})

describe("configure's badge (RB-12D)", () => {
	function stub(d: PlaybookNodeType, marks?: Map<string, NodeIssueMark>) {
		const node: BuilderNode = { id: "n1", type: "playbook", position: { x: 0, y: 0 }, data: { def: d, bindings: {}, result: null, params: {}, foreach: null } }
		const selected = ref(node)
		const ctx: Record<string, unknown> = {
			selectedNode: selected,
			selectedId: ref<string | null>("n1"),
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
			customerCode: ref(null),
			runStatus: ref(null),
			cat: null,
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
		if (marks) ctx.issueMarks = ref(marks)
		return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
	}

	it("shows the type's reason at the top of Configure (no issueMarks in the context)", async () => {
		const w = stub(def({ available: false, unavailable_reason: REASON }))
		await flushPromises()
		const line = w.find('[data-test="cfg-may-not-run"]')
		expect(line.text()).toContain(MAY_NOT_RUN_WORD)
		expect(line.text()).toContain(REASON)
		expect(line.find("b").exists()).toBe(false)
		w.unmount()
	})

	it("shows a block_unavailable warning from the issue marks, and nothing for an available block", async () => {
		const w = stub(def({ available: null }), new Map([["n1", mark([UNAVAIL_ITEM])]]))
		await flushPromises()
		expect(w.find('[data-test="cfg-may-not-run"]').text()).toContain(UNAVAIL_ITEM.message)
		w.unmount()
		const ok = stub(def({ available: true }), new Map())
		await flushPromises()
		expect(ok.find('[data-test="cfg-may-not-run"]').exists()).toBe(false)
		ok.unmount()
	})
})

vi.mock("naive-ui", async importOriginal => {
	const real = await importOriginal<typeof import("naive-ui")>()
	const passthrough = (name: string, cls: string) => defineComponent({ name, setup: (_p, { slots }) => () => h("div", { class: cls }, slots.default?.()) })
	return {
		...real,
		NDrawer: defineComponent({
			name: "NDrawer",
			props: { show: Boolean },
			setup: (p, { slots }) => () => h("div", { class: "n-drawer" }, p.show ? slots.default?.() : [])
		}),
		NDrawerContent: passthrough("NDrawerContent", "n-drawer-content"),
		// every tab pane rendered, so a template and a saved row show together
		NTabs: passthrough("NTabs", "n-tabs"),
		NTabPane: passthrough("NTabPane", "n-tabpane"),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

describe("library rows (RB-12D)", () => {
	function row(id: string, isTemplate: boolean, unavailable: string[] | null | undefined) {
		return {
			id,
			name: `Playbook ${id}`,
			description: "",
			tags: [],
			customer_code: null,
			enabled: true,
			is_template: isTemplate,
			node_count: 3,
			created_by: null,
			updated_at: null,
			...(unavailable === undefined ? {} : { unavailable_types: unavailable })
		}
	}
	function render(templates: ReturnType<typeof row>[], saved: ReturnType<typeof row>[]) {
		const t = ref(templates)
		const s = ref(saved)
		const ctx = {
			libraryOpen: ref(true),
			librarySearch: ref(""),
			templates: t,
			savedPlaybooks: s,
			filteredTemplates: t,
			filteredSavedPlaybooks: s,
			libraryLoading: ref(false),
			history: ref([]),
			loadPlaybook: vi.fn(),
			deletePlaybook: vi.fn(),
			canDeletePlaybook: () => true,
			openRun: vi.fn(),
			runAge: () => "",
			cat: { nodeTypes: ref([def({ available: false, unavailable_reason: REASON })]) }
		}
		return mount(LibraryPanel, { global: { provide: { [BuilderKey]: ctx }, stubs: { LibraryPreview: PreviewStub } }, attachTo: document.body })
	}

	it("says which block types may not run on a template and a saved row, outside the load control", async () => {
		const w = render([row("template:a", true, ["velociraptor_command"])], [row("p1", false, ["velociraptor_command"])])
		await flushPromises()
		// the saved row, then the template's in its scenario (it names none: Other)
		for (const entry of [ENTRY.saved, ENTRY.other]) {
			await openEntry(w, entry)
			// the row says it in a word, its preview why
			expect(w.findAll('.rb-lib-item [data-test="lib-may-not-run-tag"]').map(t => t.text()), entry).toEqual([MAY_NOT_RUN_WORD])
			await openPreview(w)
			const lines = w.findAll('[data-test="lib-may-not-run"]')
			expect(lines, entry).toHaveLength(1)
			expect(lines[0].text()).toBe(`${MAY_NOT_RUN_WORD} · Run a command: ${REASON}`)
			expect(lines[0].element.closest("[role=button]")).toBeNull()
			expect(lines[0].find("b").exists()).toBe(false)
			expect(w.find('[data-test="lib-preview-may-not-run"]').text()).toBe(MAY_NOT_RUN_WORD)
		}
		w.unmount()
	})

	it("says nothing for an unknown (null or absent) or an empty list", async () => {
		const w = render([row("template:a", true, null), row("template:b", true, undefined)], [row("p1", false, [])])
		await flushPromises()
		for (const entry of [ENTRY.saved, ENTRY.other]) {
			await openEntry(w, entry)
			expect(w.findAll(".rb-lib-item").length, entry).toBeGreaterThan(0)
			for (const b of w.findAll('[data-test="lib-preview"]')) {
				await openPreview(w, b.attributes("data-row"))
				expect(w.find('[data-test="lib-may-not-run"]').exists()).toBe(false)
			}
			expect(w.find('[data-test="lib-may-not-run-tag"]').exists()).toBe(false)
		}
		w.unmount()
	})
})
