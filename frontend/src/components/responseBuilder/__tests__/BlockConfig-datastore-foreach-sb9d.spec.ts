/**
 * SB-9D: a Shuffle datastore read or write in a for-each in Configure and Advanced. A looping block whose key reads no
 * item says, under its key, what the server would refuse (its fixed text); a read listing its category can't loop (the
 * server's text in Advanced, no list picker, "Stop looping" when one was set, and the list-in-foreach warning under Read
 * instead of the list note); the Advanced tab's note says how a datastore loop goes (25 items, one read or write each).
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import {
	DATASTORE_FOREACH_ITEM_UNUSED_TEXT,
	DATASTORE_FOREACH_READ_NOTE,
	DATASTORE_FOREACH_WRITE_NOTE,
	DATASTORE_LIST_IN_FOREACH_TEXT,
	datastoreItemRemedy,
	LIST_MODE_NOTE
} from "../shuffleDatastore"
import { CUSTOMER, shuffleSources } from "./fixtures/shuffle"
import { datastoreReadDef, datastoreWriteDef } from "./fixtures/shuffleDatastore"

/** Advanced is a disclosure at the end of the block's settings: open it (it starts open on a loop the run refuses). */
async function openAdvanced(w: { find: (s: string) => { attributes: (n: string) => string | undefined; trigger: (e: string) => Promise<unknown> } }) {
	const head = w.find("[data-test=cfg-disc-advanced]")
	if (head.attributes("aria-expanded") !== "true") await head.trigger("click")
}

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

function stub(node: BuilderNode, others: BuilderNode[] = []) {
	const selected = ref(node)
	const sources = shuffleSources()
	const cat = { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref<string | null>(CUSTOMER), load: vi.fn() }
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
		nodes: computed(() => [selected.value, ...others]),
		edges: ref([]),
		customerCode: ref(CUSTOMER),
		runStatus: ref(null),
		cat,
		blockRef: (id: string) => (id === "vt" ? "virustotal_reputation_1" : id),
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
	return { ctx, selected }
}

function render(ctx: Record<string, unknown>) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

const LOOP = { node: "list", path: "items" }

function looping(def: PlaybookNodeType, bindings: Record<string, PlaybookBinding>): BuilderNode {
	const n = builderNode("ds", def, bindings)
	n.data.foreach = { ...LOOP }
	return n
}

async function advanced(ctx: Record<string, unknown>) {
	const w = render(ctx)
	await flushPromises()
	await openAdvanced(w)
	await nextTick()
	return w
}

function buttons(w: ReturnType<typeof render>, text: string) {
	return w.findAll("button").filter(b => b.text().includes(text))
}

describe("blockConfig: a datastore block in a for-each (SB-9D)", () => {
	it("warns under a looping read's typed key that it reads no item", async () => {
		const { ctx } = stub(looping(datastoreReadDef(), { mode: "key", key: "seen:1", category: "" }))
		const w = render(ctx)
		await flushPromises()
		const warn = w.find("[data-test='ds-notes-key'] [data-test='ds-warning']")
		expect(warn.exists()).toBe(true)
		expect(warn.text()).toBe(DATASTORE_FOREACH_ITEM_UNUSED_TEXT)
		w.unmount()
	})

	it("says nothing of the kind when the key reads the item, or when the block doesn't loop", async () => {
		const a = stub(looping(datastoreReadDef(), { mode: "key", key: { item: "" }, category: "" }))
		const w = render(a.ctx)
		await flushPromises()
		expect(w.text()).not.toContain(DATASTORE_FOREACH_ITEM_UNUSED_TEXT)
		w.unmount()
		const b = stub(builderNode("ds", datastoreReadDef(), { mode: "key", key: "seen:1", category: "" }))
		const w2 = render(b.ctx)
		await flushPromises()
		expect(w2.text()).not.toContain(DATASTORE_FOREACH_ITEM_UNUSED_TEXT)
		w2.unmount()
	})

	it("a read listing its category, not looping: the server's text in Advanced and no list picker", async () => {
		const { ctx } = stub(builderNode("ds", datastoreReadDef(), { mode: "list", key: "", category: "" }))
		const w = await advanced(ctx)
		expect(w.text()).toContain(DATASTORE_LIST_IN_FOREACH_TEXT)
		expect(buttons(w, "Choose a list to loop over")).toHaveLength(0)
		expect(buttons(w, "Stop looping")).toHaveLength(0)
		w.unmount()
	})

	it("a looping read listing its category: the refusal, Stop looping, the warning under Read and no list note", async () => {
		const { ctx } = stub(looping(datastoreReadDef(), { mode: "list", key: "", category: "" }))
		const w = await advanced(ctx)
		expect(w.text()).toContain(DATASTORE_LIST_IN_FOREACH_TEXT)
		const stop = buttons(w, "Stop looping")
		expect(stop).toHaveLength(1)
		await stop[0].trigger("click")
		expect(ctx.setForeachNode).toHaveBeenCalledWith(expect.objectContaining({ id: "ds" }), null)
		expect(w.find("[data-test='ds-notes-mode'] [data-test='ds-warning']").text()).toBe(DATASTORE_LIST_IN_FOREACH_TEXT)
		expect(w.find("[data-test='ds-list-mode']").exists()).toBe(false)
		expect(w.text()).not.toContain(LIST_MODE_NOTE)
		w.unmount()
	})

	it("the Advanced note says how a datastore read or write loops", async () => {
		const r = stub(builderNode("ds", datastoreReadDef(), { mode: "key", key: "x", category: "" }))
		const w = await advanced(r.ctx)
		expect(buttons(w, "Choose a list to loop over")).toHaveLength(1)
		expect(w.find(".rb-foreach-note").text()).toBe(DATASTORE_FOREACH_READ_NOTE)
		w.unmount()
		const wr = stub(builderNode("ds", datastoreWriteDef(), { key: "x", value: "y", category: "" }))
		const w2 = await advanced(wr.ctx)
		expect(w2.find(".rb-foreach-note").text()).toBe(DATASTORE_FOREACH_WRITE_NOTE)
		w2.unmount()
	})
})

describe("blockConfig: the Advanced tab of a looping datastore block that reads no item (SB-9D)", () => {
	it("a looping read with a typed key: the server's text and the builder's fix beside the loop", async () => {
		const { ctx } = stub(looping(datastoreReadDef(), { mode: "key", key: "seen:1", category: "" }))
		const w = await advanced(ctx)
		expect(w.find("[data-test='foreach-item-unused']").text()).toBe(DATASTORE_FOREACH_ITEM_UNUSED_TEXT)
		const remedy = w.find("[data-test='foreach-item-remedy']").text()
		expect(remedy).toBe(datastoreItemRemedy("shuffle_datastore_read"))
		expect(remedy).toContain("bind the key to the current item")
		expect(remedy).not.toContain("value")
		w.unmount()
	})

	it("a looping write names its key or its value", async () => {
		const { ctx } = stub(looping(datastoreWriteDef(), { key: "seen", value: "x", category: "" }))
		const w = await advanced(ctx)
		expect(w.find("[data-test='foreach-item-unused']").exists()).toBe(true)
		expect(w.find("[data-test='foreach-item-remedy']").text()).toContain("bind the key or the value to the current item")
		w.unmount()
	})

	it("says nothing when the key or a write's value reads the item, when it doesn't loop, or when listing", async () => {
		for (const node of [
			looping(datastoreReadDef(), { mode: "key", key: { item: "" }, category: "" }),
			looping(datastoreWriteDef(), { key: "seen", value: { item: "" }, category: "" }),
			builderNode("ds", datastoreReadDef(), { mode: "key", key: "seen:1", category: "" }),
			looping(datastoreReadDef(), { mode: "list", key: "", category: "" })
		]) {
			const { ctx } = stub(node)
			const w = await advanced(ctx)
			expect(w.find("[data-test='foreach-item-unused']").exists()).toBe(false)
			expect(w.find("[data-test='foreach-item-remedy']").exists()).toBe(false)
			w.unmount()
		}
	})

	it("the key's notes carry the same fix under the warning", async () => {
		const { ctx } = stub(looping(datastoreReadDef(), { mode: "key", key: "seen:1", category: "" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='ds-notes-key']").text()).toContain(datastoreItemRemedy("shuffle_datastore_read") ?? "missing")
		w.unmount()
	})
})
