/**
 * RB-19 and RB-25 in a block's Configure tab. RB-19: the last-run line reads a whole-second 0 the server says it measured
 * (duration_precision "s") as "ran in under 1 s", and keeps "started ..." for a 0 it can't vouch for. RB-25: picking a
 * datastore key compares its category with the category a blank typed one reads, which is the server's default category
 * (from the categories answer the browser cached), else "copilot". The browser is a stub that emits a pick.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { browseCategoriesCache, categoriesView } from "../shuffleDatastoreBrowse"
import { CUSTOMER, shuffleSources } from "./fixtures/shuffle"
import { datastoreReadDef } from "./fixtures/shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../AppsBrowser.vue", () => ({
	default: defineComponent({ name: "AppsBrowser", props: { catalog: { type: Object, default: null } }, setup: () => () => h("div") })
}))
vi.mock("../BindingField.vue", () => ({
	default: defineComponent({
		name: "BindingField",
		props: { input: { type: Object, required: true }, node: Object, pickers: Object },
		setup: props => () => h("div", { class: "bf-stub", "data-input": (props.input as { name: string }).name })
	})
}))
vi.mock("../ShuffleDatastoreBrowser.vue", () => ({
	default: defineComponent({
		name: "ShuffleDatastoreBrowser",
		props: { catalog: Object, purpose: String, category: String, keyPickable: Boolean, listMode: Boolean },
		emits: ["use", "pick-category"],
		setup: (props, { emit }) => () =>
			h("div", {
				class: "dsb-stub",
				"data-purpose": props.purpose,
				"data-category": props.category,
				"data-key-pickable": String(props.keyPickable),
				"data-list-mode": String(props.listMode)
			}, [
				h("button", { class: "dsb-use-default", onClick: () => emit("use", "seen:1", "copilot_x") }),
				h("button", { class: "dsb-use-copilot", onClick: () => emit("use", "seen:2", "copilot") })
			])
	})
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

function builderNode(id: string, def: PlaybookNodeType, bindings: Record<string, PlaybookBinding>): BuilderNode {
	return { id, type: "playbook", position: { x: 0, y: 0 }, data: { def, bindings, result: null, params: {}, foreach: null } }
}

function stub(node: BuilderNode) {
	const selected = ref(node)
	const sources = shuffleSources()
	const cat = { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref<string | null>(CUSTOMER), load: vi.fn() }
	const setLiteral = vi.fn((n: BuilderNode, name: string, value: string) => {
		n.data.bindings[name] = value
	})
	const ctx: Record<string, unknown> = {
		selectedNode: selected,
		selectedId: ref<string | null>(node.id),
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
		cat,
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
		setLiteral,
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
	return { ctx, selected, setLiteral }
}

function render(ctx: Record<string, unknown>) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

const T0 = "2026-11-30T10:00:00.000Z"

describe("blockConfig: the last run's duration (RB-19)", () => {
	it("a whole-second 0 the server measured (duration_precision s) ran 'under 1 s'", async () => {
		const n = builderNode("rd", datastoreReadDef(), { mode: "key", key: "k" })
		n.data.result = { node_id: "rd", node_type: n.data.def.type, status: "ok", summary: "done", started_at: T0, finished_at: T0, duration_ms: 0, duration_precision: "s" }
		const { ctx } = stub(n)
		const w = render(ctx)
		await flushPromises()
		const line = w.find(".rb-cfg-lastrun").text()
		expect(line).toContain("ran in under 1 s")
		expect(line).not.toMatch(/\b0 ?ms\b/)
		w.unmount()
	})

	it("the same equal times without a precision from the server keep 'started ...'", async () => {
		const n = builderNode("rd", datastoreReadDef(), { mode: "key", key: "k" })
		n.data.result = { node_id: "rd", node_type: n.data.def.type, status: "ok", summary: "done", started_at: T0, finished_at: T0 }
		const { ctx } = stub(n)
		const w = render(ctx)
		await flushPromises()
		const line = w.find(".rb-cfg-lastrun").text()
		expect(line).toContain("started ")
		expect(line).not.toContain("ran in")
		w.unmount()
	})

	it("a whole-second 2 s run reads 'ran in 2 s', never '2.0 s'", async () => {
		const n = builderNode("rd", datastoreReadDef(), { mode: "key", key: "k" })
		n.data.result = { node_id: "rd", node_type: n.data.def.type, status: "ok", summary: "done", started_at: T0, finished_at: "2026-11-30T10:00:02.000Z" }
		const { ctx } = stub(n)
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-cfg-lastrun").text()).toContain("ran in 2 s")
		w.unmount()
	})
})

describe("blockConfig: using a datastore key with the server's default category (RB-25)", () => {
	it("a blank category reads the server's default: a key in it writes no category, a key in 'copilot' writes one", async () => {
		const { ctx, selected, setLiteral } = stub(builderNode("rd", datastoreReadDef(), { mode: "key", key: "", category: "" }))
		browseCategoriesCache(ctx.cat as object).set(CUSTOMER, categoriesView({ categories: [], default_category: "copilot_x" }))
		const w = render(ctx)
		await flushPromises()
		await w.find(".dsb-use-default").trigger("click")
		expect(setLiteral.mock.calls).toEqual([[selected.value, "key", "seen:1"]])
		await w.find(".dsb-use-copilot").trigger("click")
		expect(setLiteral.mock.calls.slice(1)).toEqual([
			[selected.value, "key", "seen:2"],
			[selected.value, "category", "copilot"]
		])
		w.unmount()
	})

	it("without a server default a blank category reads 'copilot': a key there writes no category", async () => {
		const { ctx, selected, setLiteral } = stub(builderNode("rd", datastoreReadDef(), { mode: "key", key: "", category: "" }))
		const w = render(ctx)
		await flushPromises()
		await w.find(".dsb-use-copilot").trigger("click")
		expect(setLiteral.mock.calls).toEqual([[selected.value, "key", "seen:2"]])
		await w.find(".dsb-use-default").trigger("click")
		expect(setLiteral.mock.calls.slice(1)).toEqual([
			[selected.value, "key", "seen:1"],
			[selected.value, "category", "copilot_x"]
		])
		w.unmount()
	})
})
