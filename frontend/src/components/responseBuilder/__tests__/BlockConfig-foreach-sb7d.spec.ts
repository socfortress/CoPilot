/**
 * SB-7D: the Advanced tab's "For each" on Shuffle blocks. A Shuffle write block can't loop (the server's own text, no
 * list picker) and still offers "Stop looping" for a loop set before, which clears it; a Shuffle read block offers the
 * list picker with the note that it runs over at most 10 items, each one app run; a change block keeps its text.
 */
import type { ShuffleData, ShuffleSourceState } from "../catalog"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { CHANGE_NO_LOOP_TEXT, LOGIC_IN_FOREACH_TEXT, RUNS_IN_FOREACH_TEXT, SHUFFLE_FOREACH_NOTE, SHUFFLE_IN_FOREACH_TEXT } from "../shuffleForeach"
import { CUSTOMER, shuffleData, shuffleDefs, shuffleSources } from "./fixtures/shuffle"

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
	default: defineComponent({
		name: "AppsBrowser",
		props: { catalog: { type: Object, default: null }, density: String, pick: Boolean, scopeAppId: { type: String, default: null } },
		emits: ["pick", "add"],
		setup: props => () => h("div", { class: "appsbrowser-stub", "data-scope": props.scopeAppId })
	})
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

function defOf(type: string) {
	const d = shuffleDefs({ environment: true }).find(x => x.type === type)
	if (!d) throw new Error(`no def ${type}`)
	return d
}

function shuffleNode(type: string, bindings: Record<string, unknown>, result: PlaybookNodeRun | null = null, def = defOf(type)) {
	return { id: "s1", data: { def, bindings, params: {}, result, name: "", foreach: null as { node: string; path: string } | null } }
}

/** The catalogue as the builder holds it: the model and the Shuffle source (absent `sources`: not exposed). */
function catOf(state: Partial<ShuffleSourceState> = {}, opts: { sources?: boolean; customer?: string | null } = {}) {
	const sources = shuffleSources(state)
	return {
		model: ref(buildCatalog(sources)),
		...(opts.sources === false ? {} : { sources: ref(sources) }),
		shuffleCustomer: ref<string | null>(opts.customer === undefined ? CUSTOMER : opts.customer),
		load: vi.fn()
	}
}

function withData(over: Partial<ShuffleData>): Partial<ShuffleSourceState> {
	return { data: shuffleData(CUSTOMER, over) }
}

function stub(node: ReturnType<typeof shuffleNode>, cat: ReturnType<typeof catOf>) {
	const selected = ref(node)
	const setLiteral = vi.fn((n: { data: { bindings: Record<string, unknown> } }, name: string, value: string) => {
		n.data.bindings[name] = value
	})
	const ctx: Record<string, unknown> = {
		selectedNode: selected,
		selectedId: ref<string | null>("s1"),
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

async function advanced(node: ReturnType<typeof shuffleNode>) {
	const { ctx } = stub(node, catOf(withData({})))
	const w = render(ctx)
	await flushPromises()
	await openAdvanced(w)
	await nextTick()
	return { w, ctx }
}

function buttons(w: ReturnType<typeof render>, text: string) {
	return w.findAll("button").filter(b => b.text().includes(text))
}

const BINDINGS = { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "" }

describe("blockConfig: For each on Shuffle blocks (SB-7D)", () => {
	it("a Shuffle write block can't loop: the server's text, no list picker", async () => {
		const { w } = await advanced(shuffleNode("shuffle_action_write", BINDINGS))
		expect(w.text()).toContain(SHUFFLE_IN_FOREACH_TEXT)
		expect(buttons(w, "Choose a list to loop over")).toHaveLength(0)
		expect(buttons(w, "Stop looping")).toHaveLength(0)
		expect(w.text()).not.toContain(SHUFFLE_FOREACH_NOTE)
		w.unmount()
	})

	it("a Shuffle write block with a loop set before still offers Stop looping, which clears it", async () => {
		const node = shuffleNode("shuffle_action_write", BINDINGS)
		const looped = { ...node, data: { ...node.data, foreach: { node: "es", path: "events" } } }
		const { w, ctx } = await advanced(looped)
		expect(w.text()).toContain(SHUFFLE_IN_FOREACH_TEXT)
		const stop = buttons(w, "Stop looping")
		expect(stop).toHaveLength(1)
		expect(buttons(w, "Change the list")).toHaveLength(0)
		await stop[0].trigger("click")
		expect(ctx.setForeachNode).toHaveBeenCalledWith(looped, null)
		w.unmount()
	})

	it("a Shuffle read block offers the list picker and the 10-items note", async () => {
		const { w } = await advanced(shuffleNode("shuffle_action_read", BINDINGS))
		expect(buttons(w, "Choose a list to loop over")).toHaveLength(1)
		expect(w.find(".rb-foreach-note").text()).toBe(SHUFFLE_FOREACH_NOTE)
		expect(w.text()).not.toContain(SHUFFLE_IN_FOREACH_TEXT)
		w.unmount()
	})

	it("a change block keeps its own text", async () => {
		const { app: _app, ...base } = defOf("shuffle_action_write")
		const changeDef = { ...base, type: "velociraptor_quarantine", label: "Quarantine", risk: "change" as const }
		const { w } = await advanced(shuffleNode("velociraptor_quarantine", {}, null, changeDef))
		expect(w.text()).toContain(CHANGE_NO_LOOP_TEXT)
		expect(buttons(w, "Choose a list to loop over")).toHaveLength(0)
		w.unmount()
	})
})

describe("blockConfig: For each on Shuffle workflow blocks (SB-7D review)", () => {
	it("a Shuffle workflow read block offers the list picker and the 10-items note", async () => {
		const { w } = await advanced(shuffleNode("shuffle_workflow_read", {}))
		expect(buttons(w, "Choose a list to loop over")).toHaveLength(1)
		expect(w.find(".rb-foreach-note").text()).toBe(SHUFFLE_FOREACH_NOTE)
		w.unmount()
	})

	it("recent runs of a Shuffle workflow can't loop: the server's text, no list picker", async () => {
		const runsDef = { ...defOf("shuffle_workflow_read"), type: "shuffle_workflow_runs", label: "Recent runs of a Shuffle workflow" }
		const { w } = await advanced(shuffleNode("shuffle_workflow_runs", {}, null, runsDef))
		expect(w.text()).toContain(RUNS_IN_FOREACH_TEXT)
		expect(buttons(w, "Choose a list to loop over")).toHaveLength(0)
		expect(w.text()).not.toContain(SHUFFLE_FOREACH_NOTE)
		w.unmount()
	})
})

describe("blockConfig: the logic blocks never loop (RB-2D)", () => {
	function logicDef(type: string) {
		const { app: _app, ...base } = defOf("shuffle_action_read")
		return { ...base, type, label: type, category: "logic" as const, risk: "read" as const }
	}

	it("a Decision shows the server's text and no list picker", async () => {
		const { w } = await advanced(shuffleNode("decision", {}, null, logicDef("decision")))
		expect(w.text()).toContain(LOGIC_IN_FOREACH_TEXT)
		expect(buttons(w, "Choose a list to loop over")).toHaveLength(0)
		expect(buttons(w, "Stop looping")).toHaveLength(0)
		w.unmount()
	})

	it("a saved playbook's looped Decision shows the text and only Stop looping, which clears it", async () => {
		const node = shuffleNode("decision", {}, null, logicDef("decision"))
		const looped = { ...node, data: { ...node.data, foreach: { node: "es", path: "events" } } }
		const { w, ctx } = await advanced(looped)
		expect(w.text()).toContain(LOGIC_IN_FOREACH_TEXT)
		expect(buttons(w, "Change the list")).toHaveLength(0)
		const stop = buttons(w, "Stop looping")
		expect(stop).toHaveLength(1)
		await stop[0].trigger("click")
		expect(ctx.setForeachNode).toHaveBeenCalledWith(looped, null)
		w.unmount()
	})

	it("a Join and a Sub-playbook block can't loop either", async () => {
		for (const type of ["join", "subplaybook"]) {
			const { w } = await advanced(shuffleNode(type, {}, null, logicDef(type)))
			expect([type, w.text().includes(LOGIC_IN_FOREACH_TEXT)]).toEqual([type, true])
			expect([type, buttons(w, "Choose a list to loop over").length]).toEqual([type, 0])
			w.unmount()
		}
	})

	it("a saved looped Decision still says what it loops over, and that Stop looping empties its current-item inputs", async () => {
		const node = shuffleNode("decision", { value: { item: "host" } }, null, logicDef("decision"))
		const looped = { ...node, data: { ...node.data, foreach: { node: "es", path: "events" } } }
		const { w } = await advanced(looped)
		expect(w.find("[data-test=foreach-refused-source]").exists()).toBe(true)
		expect(w.find("[data-test=foreach-refused-source]").text()).toContain("loops over:")
		expect(w.find("[data-test=foreach-refused-clears]").text()).toBe("Stop looping also empties every input that reads the current item.")
		w.unmount()
	})

	it("neither line shows without a loop, and the clearing note only when an input reads the current item", async () => {
		const { w } = await advanced(shuffleNode("decision", { value: { item: "host" } }, null, logicDef("decision")))
		expect(w.find("[data-test=foreach-refused-source]").exists()).toBe(false)
		expect(w.find("[data-test=foreach-refused-clears]").exists()).toBe(false)
		w.unmount()
		const node = shuffleNode("decision", { value: "web-01" }, null, logicDef("decision"))
		const looped = { ...node, data: { ...node.data, foreach: { node: "es", path: "events" } } }
		const second = await advanced(looped)
		expect(second.w.find("[data-test=foreach-refused-source]").exists()).toBe(true)
		expect(second.w.find("[data-test=foreach-refused-clears]").exists()).toBe(false)
		second.w.unmount()
	})
})
