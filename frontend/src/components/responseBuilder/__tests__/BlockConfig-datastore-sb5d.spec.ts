/**
 * SB-5D: a Shuffle datastore block in Configure. The read's mode hides a typed key while it lists a category (the key's
 * binding is kept), but keeps a key bound to a value on screen with a Clear button (the server still checks it); the key, category and value carry their notes, the value a live UTF-8 byte counter;
 * fetched data bound to a key or category (read, write or delete) shows the datastore refusal in DATASTORE_UNTRUSTED_ID's
 * words, never the endpoint-command warning; and no Shuffle action card is shown.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { DATASTORE_UNTRUSTED_TEXT } from "../actionDoc"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { LIST_MODE_KEY_NOTE, LIST_MODE_NOTE, OVER_LIMIT_TEXT, valueCounterText, valueStats } from "../shuffleDatastore"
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

const VT_DEF: PlaybookNodeType = {
	type: "virustotal_ioc",
	label: "VirusTotal reputation",
	category: "enrichment",
	description: "",
	inputs: [],
	required_scopes: ["admin", "analyst"],
	output_kind: "generic",
	risk: "read",
	taint: "untrusted",
	app: "virustotal"
}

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

function inputs(w: ReturnType<typeof render>): string[] {
	return w.findAll(".bf-stub").map(x => x.attributes("data-input") ?? "")
}

describe("blockConfig: the read's mode (SB-5D)", () => {
	it("hides the key while it lists a category, keeps its binding, and says the key is not used", async () => {
		const node = builderNode("rd", datastoreReadDef(), { mode: "list", key: "seen:1", category: "" })
		const { ctx, selected } = stub(node)
		const w = render(ctx)
		await flushPromises()
		expect(inputs(w)).toEqual(["mode", "category"])
		expect(selected.value.data.bindings.key).toBe("seen:1")
		expect(w.find("[data-test='ds-list-mode']").text()).toBe(LIST_MODE_NOTE)
		expect(w.find("[data-test='ds-notes-key']").exists()).toBe(false)
		selected.value.data.bindings.mode = "key"
		await nextTick()
		expect(inputs(w)).toEqual(["mode", "key", "category"])
		expect(w.find("[data-test='ds-list-mode']").exists()).toBe(false)
		w.unmount()
	})
})

describe("blockConfig: a list-mode read whose key is still bound (SB-5D)", () => {
	const vt = builderNode("vt", VT_DEF, {})

	it("keeps the Key field on screen with the refusal and a way to clear the key", async () => {
		const node = builderNode("rd", datastoreReadDef(), { mode: "list", key: { node: "vt", path: "ioc" }, category: "" })
		const { ctx, selected } = stub(node, [vt])
		const w = render(ctx)
		await flushPromises()
		// the server refuses fetched data in the key whatever the mode, so the field the refusal names stays shown
		expect(inputs(w)).toEqual(["mode", "key", "category"])
		expect(w.find("[data-test='ds-taint-warn']").text()).toContain("key ← from virustotal_reputation_1")
		expect(w.find("[data-test='ds-notes-key']").text()).toContain(LIST_MODE_KEY_NOTE)
		expect(w.find("[data-test='ds-list-mode']").text()).toBe(LIST_MODE_NOTE)
		expect(LIST_MODE_NOTE).not.toContain("the key is not used")
		const clear = w.find("[data-test='ds-clear-key']")
		expect(clear.exists()).toBe(true)
		await clear.trigger("click")
		expect(ctx.setLiteral).toHaveBeenCalledWith(selected.value, "key", "")
		// once the key is a typed value again, the field hides and the refusal goes
		selected.value.data.bindings.key = ""
		await nextTick()
		expect(inputs(w)).toEqual(["mode", "category"])
		expect(w.find("[data-test='ds-taint-warn']").exists()).toBe(false)
		expect(w.find("[data-test='ds-clear-key']").exists()).toBe(false)
		w.unmount()
	})

	it("a key bound to an alert entity stays shown too, with no refusal", async () => {
		const node = builderNode("rd", datastoreReadDef(), { mode: "list", key: { entity: "host" }, category: "" })
		const { ctx } = stub(node)
		const w = render(ctx)
		await flushPromises()
		expect(inputs(w)).toEqual(["mode", "key", "category"])
		expect(w.find("[data-test='ds-taint-warn']").exists()).toBe(false)
		expect(w.find("[data-test='ds-clear-key']").exists()).toBe(true)
		w.unmount()
	})

	it("a write never shows the clear button", async () => {
		const { ctx } = stub(builderNode("wr", datastoreWriteDef(), { key: { entity: "host" }, value: "v", category: "", mode: "list" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='ds-clear-key']").exists()).toBe(false)
		w.unmount()
	})
})

describe("blockConfig: the datastore field notes (SB-5D)", () => {
	it("shows notes under the key, category and value, and the value's counter follows what is typed", async () => {
		const node = builderNode("wr", datastoreWriteDef(), { key: "a_b", value: "abc", category: "Copilot_X" })
		const { ctx, selected } = stub(node)
		const w = render(ctx)
		await flushPromises()
		for (const name of ["key", "value", "category"]) expect(w.find(`[data-test='ds-notes-${name}']`).exists(), name).toBe(true)
		expect(w.find("[data-test='ds-notes-key']").text()).toContain("can't hold _")
		expect(w.find("[data-test='ds-notes-category']").text()).toBe("Stored as copilot_x")
		// a well-formed key adds nothing under the field: its rule is the server's help, said once
		selected.value.data.bindings.key = "isolated:WIN-01"
		await nextTick()
		expect(w.find("[data-test='ds-notes-key']").exists()).toBe(false)
		expect(w.find("[data-test='ds-counter']").text()).toBe(valueCounterText(valueStats("abc")))
		selected.value.data.bindings.value = "é".repeat(10)
		await nextTick()
		expect(w.find("[data-test='ds-counter']").text()).toBe("20 of 65,536 bytes (64 KB, UTF-8)")
		// the count is plain text (it changes on every keystroke); only crossing 64 KB is announced
		expect(w.find("[data-test='ds-counter']").attributes("role")).toBeUndefined()
		expect(w.find("[data-test='ds-counter']").attributes("aria-live")).toBeUndefined()
		const live = w.find("[data-test='ds-counter-live']")
		expect(live.attributes("aria-live")).toBe("polite")
		expect(live.text()).toBe("")
		selected.value.data.bindings.value = "a".repeat(65537)
		await nextTick()
		expect(w.find("[data-test='ds-counter-live']").text()).toBe(OVER_LIMIT_TEXT)
		selected.value.data.bindings.value = "abcd"
		await nextTick()
		expect(w.find("[data-test='ds-counter-live']").text()).toBe("")
		w.unmount()
	})

	it("shows no Shuffle action card", async () => {
		const { ctx } = stub(builderNode("wr", datastoreWriteDef(), { key: "k", value: "v", category: "" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.text()).not.toContain("Choose a Shuffle action")
		expect(w.text()).not.toContain("Choose a workflow")
		w.unmount()
	})
})

describe("blockConfig: fetched data in a datastore key (SB-5D)", () => {
	const vt = builderNode("vt", VT_DEF, {})

	for (const def of [datastoreReadDef(), datastoreWriteDef()]) {
		it(`${def.type}: shows the datastore refusal in DATASTORE_UNTRUSTED_ID's words`, async () => {
			const { ctx } = stub(builderNode("ds", def, { key: { node: "vt", path: "ioc" }, value: "x", category: "" }), [vt])
			const w = render(ctx)
			await flushPromises()
			const box = w.find("[data-test='ds-taint-warn']")
			expect(box.exists()).toBe(true)
			expect(box.text()).toContain(DATASTORE_UNTRUSTED_TEXT)
			expect(box.text()).toContain("key ← from virustotal_reputation_1")
			w.unmount()
		})
	}

	it("a delete with a fetched key shows the datastore refusal, never the endpoint command warning", async () => {
		const { ctx } = stub(builderNode("del", datastoreDeleteDef(), { key: { node: "vt", path: "ioc" }, category: "" }), [vt])
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='ds-taint-warn']").exists()).toBe(true)
		expect(w.text()).not.toContain("Fetched data in a command the endpoint runs.")
		w.unmount()
	})

	it("a fetched value (not an id input) raises no datastore refusal", async () => {
		const { ctx } = stub(builderNode("wr", datastoreWriteDef(), { key: "k", value: { node: "vt", path: "ioc" }, category: "" }), [vt])
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='ds-taint-warn']").exists()).toBe(false)
		w.unmount()
	})
})
