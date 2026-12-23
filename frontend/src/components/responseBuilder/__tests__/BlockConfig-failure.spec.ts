/**
 * CF-7 in the block config panel: the Connections menu offers "Run on failure" for a block that can fail (and keeps
 * it listed for an edge that already is one), never for a Join; a Decision whose value reads a block's block_status
 * offers the server's block_status_values as one-click comparisons ("Succeeded?", "Failed?", "Outcome unknown?"),
 * which set operator "equals" and the value and mark the picked chip pressed; a catalogue without the new fields
 * shows no chips and does not break.
 */
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { categorySources, CUSTOMER } from "./fixtures/shuffle"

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

const DECISION: PlaybookNodeType = {
	type: "decision",
	label: "Decision",
	category: "logic",
	description: "Branch on a value",
	inputs: [
		{ name: "value", label: "Value", kind: "entity", required: true },
		{ name: "operator", label: "Condition", kind: "select", required: true, options: ["is_present", "equals", "not_equals"] },
		{ name: "compare", label: "Compare to", kind: "literal", required: false }
	],
	required_scopes: [],
	output_kind: "result",
	taint: "propagate",
	can_fail: true
}
const JOIN: PlaybookNodeType = { ...DECISION, type: "join", label: "Join", inputs: [], can_fail: false }

const BRANCH_OPTIONS = [
	{ label: "always (plain)", value: "__none__" },
	{ label: "if TRUE", value: "true" },
	{ label: "if FALSE", value: "false" }
]

function catOf(statusValues: string[] | null) {
	const sources = categorySources()
	return {
		model: ref(buildCatalog(sources)),
		sources: ref(sources),
		shuffleCustomer: ref<string | null>(CUSTOMER),
		load: vi.fn(),
		...(statusValues ? { blockStatusValues: computed(() => statusValues), blockTrustedPaths: computed(() => ["block_status"]) } : {})
	}
}

function stub(def: PlaybookNodeType, bindings: Record<string, unknown>, outgoing: { id: string; source: string; target: string; branch?: string }[] = [], statusValues: string[] | null = ["success", "failed", "unknown"]) {
	const selected = ref({ id: "d1", data: { def, bindings, params: {}, result: null, name: "decision_1", foreach: null } })
	const setLiteral = vi.fn((n: { data: { bindings: Record<string, unknown> } }, name: string, value: string) => {
		n.data.bindings[name] = value
	})
	const ctx: Record<string, unknown> = {
		selectedNode: selected,
		selectedId: ref<string | null>("d1"),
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
		edges: ref(outgoing),
		customerCode: ref(CUSTOMER),
		runStatus: ref(null),
		cat: catOf(statusValues),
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
		outgoingEdges: () => outgoing,
		setEdgeBranch: vi.fn(),
		EDGE_BRANCH_OPTIONS: BRANCH_OPTIONS,
		removeEdgeById: vi.fn()
	}
	return { ctx, selected, setLiteral }
}

function render(ctx: Record<string, unknown>) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

async function connectionOptions(w: ReturnType<typeof render>): Promise<string[][]> {
	await openAdvanced(w)
	await nextTick()
	return w.findAllComponents(NSelect)
		.map(s => (s.props("options") ?? []) as { label: string }[])
		.filter(opts => opts.some(o => o.label === "always (plain)"))
		.map(opts => opts.map(o => o.label))
}

const READS_STATUS = { value: { node: "vt", path: "block_status" }, operator: "is_present", compare: "" }

describe("blockConfig: Connections offers 'Run on failure' (CF-7)", () => {
	it("for a block that can fail", async () => {
		const { ctx } = stub(DECISION, {}, [{ id: "e1", source: "d1", target: "x" }])
		expect(await connectionOptions(render(ctx))).toEqual([["always (plain)", "if TRUE", "if FALSE", "Run on failure"]])
	})

	it("not for a Join, unless the edge already is a failure edge", async () => {
		const plain = stub(JOIN, {}, [{ id: "e1", source: "d1", target: "x" }])
		expect(await connectionOptions(render(plain.ctx))).toEqual([["always (plain)", "if TRUE", "if FALSE"]])
		const stray = stub(JOIN, {}, [{ id: "e1", source: "d1", target: "x", branch: "failure" }])
		expect(await connectionOptions(render(stray.ctx))).toEqual([["always (plain)", "if TRUE", "if FALSE", "Run on failure"]])
	})
})

describe("blockConfig: the Decision's block_status quick-picks (CF-7)", () => {
	it("shows the server's values as questions when the Decision reads a block's block_status", () => {
		const { ctx } = stub(DECISION, { ...READS_STATUS })
		const chips = render(ctx).findAll(".rb-status-chip")
		expect(chips.map(c => c.text())).toEqual(["Succeeded?", "Failed?", "Outcome unknown?"])
		expect(chips.every(c => c.attributes("aria-pressed") === "false")).toBe(true)
	})

	it("'Failed?' sets operator equals and compare failed, and marks the chip pressed", async () => {
		const { ctx, selected, setLiteral } = stub(DECISION, { ...READS_STATUS })
		const w = render(ctx)
		const failed = w.findAll(".rb-status-chip").find(c => c.text() === "Failed?")
		await failed?.trigger("click")
		expect(setLiteral).toHaveBeenCalledWith(selected.value, "operator", "equals")
		expect(setLiteral).toHaveBeenCalledWith(selected.value, "compare", "failed")
		await nextTick()
		const after = w.findAll(".rb-status-chip")
		expect(after.find(c => c.text() === "Failed?")?.attributes("aria-pressed")).toBe("true")
		expect(after.find(c => c.text() === "Succeeded?")?.attributes("aria-pressed")).toBe("false")
	})

	it("shows nothing when the value reads another path, or for a block that is not a Decision", () => {
		expect(render(stub(DECISION, { value: { node: "vt", path: "block_error" } }).ctx).find(".rb-status-chips").exists()).toBe(false)
		expect(render(stub(DECISION, { value: { entity: "ip" } }).ctx).find(".rb-status-chips").exists()).toBe(false)
		expect(render(stub({ ...DECISION, type: "format", label: "Format" }, { ...READS_STATUS }).ctx).find(".rb-status-chips").exists()).toBe(false)
	})

	it("a catalogue without the new fields shows no chips and does not break", () => {
		const w = render(stub(DECISION, { ...READS_STATUS }, [], null).ctx)
		expect(w.find(".rb-status-chips").exists()).toBe(false)
		expect(w.find(".bf-stub[data-input='compare']").exists()).toBe(true)
	})
})

// --- review fix: the quick-picks follow where the Decision sits (executor.py _edge_taken) ---------------------------
describe("blockConfig: quick-picks that could never come true are left out, with a line saying why (CF-7)", () => {
	const VT = { id: "vt", data: { def: { ...DECISION, type: "virustotal_ip", label: "VirusTotal", risk: "read" }, bindings: {}, params: {}, result: null, name: "vt", foreach: null } }
	const HANDLER = { id: "h", data: { def: { ...DECISION, type: "format", label: "Format" }, bindings: {}, params: {}, result: null, name: "h", foreach: null } }

	function placed(edges: { id: string; source: string; target: string; branch?: string }[], vtRisk = "read") {
		const s = stub(DECISION, { ...READS_STATUS })
		const vt = { ...VT, data: { ...VT.data, def: { ...VT.data.def, risk: vtRisk } } }
		s.ctx.nodes = computed(() => [s.selected.value, vt, HANDLER])
		s.ctx.edges = ref(edges)
		return s
	}

	it("on the normal path of a block with a failure path (the review's graph): only Succeeded?, and the note", () => {
		const { ctx } = placed([
			{ id: "e1", source: "vt", target: "d1" },
			{ id: "e2", source: "vt", target: "h", branch: "failure" }
		])
		const w = render(ctx)
		expect(w.findAll(".rb-status-chip").map(c => c.text())).toEqual(["Succeeded?"])
		expect(w.find(".rb-status-note").text()).toBe(
			"This Decision runs only when vt succeeds: put it on the failure path, or after a Join, to test a failure."
		)
	})

	it("after a change action's plain edge: Failed? is left out too", () => {
		const w = render(placed([{ id: "e1", source: "vt", target: "d1" }], "change").ctx)
		expect(w.findAll(".rb-status-chip").map(c => c.text())).toEqual(["Succeeded?"])
		expect(w.find(".rb-status-note").exists()).toBe(true)
	})

	it("on the failure path: only Failed?", () => {
		const w = render(placed([{ id: "e1", source: "vt", target: "d1", branch: "failure" }]).ctx)
		expect(w.findAll(".rb-status-chip").map(c => c.text())).toEqual(["Failed?"])
		expect(w.find(".rb-status-note").text()).toBe("This Decision is on the failure path of vt, so it runs only when vt failed.")
	})

	it("off both paths, or after a plain edge of a block with no failure path: every chip, no note", () => {
		for (const edges of [[], [{ id: "e1", source: "vt", target: "d1" }]]) {
			const w = render(placed(edges).ctx)
			expect(w.findAll(".rb-status-chip").map(c => c.text())).toEqual(["Succeeded?", "Failed?", "Outcome unknown?"])
			expect(w.find(".rb-status-note").exists()).toBe(false)
		}
	})
})
