/**
 * SB-17D in a datastore block's Configure tab: the datastore browser sits under the category input of the read, write
 * and delete blocks, with the block's purpose and its typed category, and is gone while the category is bound to an
 * entity or another value. Picking a category types it into the block; picking a key types the key (and the category,
 * when it differs). Keys are offered only while the key is typed and a read reads one key. The browser itself is its own
 * spec's (ShuffleDatastoreBrowser-sb17d): here it is a stub that shows what it was given.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { CUSTOMER, shuffleSources } from "./fixtures/shuffle"
import { datastoreDeleteDef, datastoreReadDef, datastoreWriteDef } from "./fixtures/shuffleDatastore"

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
				h("button", { class: "dsb-pick-cat", onClick: () => emit("pick-category", "copilot_ops") }),
				h("button", { class: "dsb-use-same", onClick: () => emit("use", "seen:1", "copilot") }),
				h("button", { class: "dsb-use-other", onClick: () => emit("use", "seen:2", "ops") })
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

/** Which input the browser follows: the BindingField stub just before it. */
function inputBefore(w: ReturnType<typeof render>): string | undefined {
	const el = w.find(".dsb-stub").element
	let prev = el.previousElementSibling
	while (prev && !prev.classList.contains("bf-stub")) prev = prev.previousElementSibling
	return prev?.getAttribute("data-input") ?? undefined
}

describe("blockConfig: the datastore browser (SB-17D)", () => {
	it("sits under the category of a read, a write and a delete, with the block's purpose and typed category", async () => {
		const cases: [PlaybookNodeType, string][] = [
			[datastoreReadDef(), "read"],
			[datastoreWriteDef(), "write"],
			[datastoreDeleteDef(), "delete"]
		]
		for (const [def, purpose] of cases) {
			const { ctx } = stub(builderNode("ds", def, { mode: "key", key: "seen:1", value: "v", category: "copilot_x" }))
			const w = render(ctx)
			await flushPromises()
			const b = w.findAll(".dsb-stub")
			expect(b, purpose).toHaveLength(1)
			expect(b[0].attributes("data-purpose")).toBe(purpose)
			expect(b[0].attributes("data-category")).toBe("copilot_x")
			expect(inputBefore(w)).toBe("category")
			w.unmount()
		}
	})

	it("an unset category is the empty typed value (the default)", async () => {
		const { ctx } = stub(builderNode("rd", datastoreReadDef(), { mode: "key", key: "" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".dsb-stub").attributes("data-category")).toBe("")
		w.unmount()
	})

	it("is gone while the category is bound to an entity", async () => {
		const { ctx, selected } = stub(builderNode("rd", datastoreReadDef(), { mode: "key", key: "", category: { entity: "host" } }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".dsb-stub").exists()).toBe(false)
		selected.value.data.bindings.category = "copilot"
		await nextTick()
		expect(w.find(".dsb-stub").exists()).toBe(true)
		w.unmount()
	})

	it("picking a category types it into the block", async () => {
		const { ctx, selected, setLiteral } = stub(builderNode("wr", datastoreWriteDef(), { key: "", value: "v", category: "" }))
		const w = render(ctx)
		await flushPromises()
		await w.find(".dsb-pick-cat").trigger("click")
		expect(setLiteral).toHaveBeenCalledWith(selected.value, "category", "copilot_ops")
		w.unmount()
	})

	it("picking a key types the key, and the category only when it differs", async () => {
		const { ctx, selected, setLiteral } = stub(builderNode("rd", datastoreReadDef(), { mode: "key", key: "", category: "" }))
		const w = render(ctx)
		await flushPromises()
		await w.find(".dsb-use-same").trigger("click")
		expect(setLiteral.mock.calls).toEqual([[selected.value, "key", "seen:1"]])
		await w.find(".dsb-use-other").trigger("click")
		expect(setLiteral.mock.calls.slice(1)).toEqual([
			[selected.value, "key", "seen:2"],
			[selected.value, "category", "ops"]
		])
		w.unmount()
	})

	it("offers keys only while the key is typed and a read reads one key", async () => {
		const { ctx, selected } = stub(builderNode("rd", datastoreReadDef(), { mode: "key", key: "", category: "" }))
		const w = render(ctx)
		await flushPromises()
		const b = () => w.find(".dsb-stub")
		expect(b().attributes("data-key-pickable")).toBe("true")
		selected.value.data.bindings.key = { entity: "hostname" }
		await nextTick()
		expect(b().attributes("data-key-pickable")).toBe("false")
		selected.value.data.bindings.key = ""
		selected.value.data.bindings.mode = "list"
		await nextTick()
		expect(b().attributes("data-key-pickable")).toBe("false")
		expect(b().attributes("data-list-mode")).toBe("true")
		w.unmount()
	})

	it("is not shown for a block that isn't a datastore block", async () => {
		const def: PlaybookNodeType = { ...datastoreReadDef(), type: "virustotal_ioc", app: "virustotal" }
		const { ctx } = stub(builderNode("vt", def, { category: "" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".dsb-stub").exists()).toBe(false)
		w.unmount()
	})
})
