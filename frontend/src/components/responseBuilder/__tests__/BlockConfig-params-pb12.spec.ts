/**
 * PB-12: a Collect or CoPilot Action block whose typed parameters are not a JSON object says, in the panel, that the
 * run refuses them (Validate names it too), as a Shuffle workflow's execution argument does; an object, a blank value
 * and another block type say nothing.
 */
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { categorySources, CUSTOMER } from "./fixtures/shuffle"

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

function def(type: string): PlaybookNodeType {
	return {
		type,
		label: type,
		category: "response",
		description: "",
		inputs: [
			{ name: "hostname", label: "Host", kind: "entity", required: true },
			{ name: "parameters", label: "Parameters", kind: "literal", required: false }
		],
		required_scopes: [],
		output_kind: "result",
		taint: "untrusted",
		can_fail: true
	}
}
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

function stub(nodeDef: PlaybookNodeType, bindings: Record<string, unknown>, outgoing: { id: string; source: string; target: string; branch?: string }[] = [], statusValues: string[] | null = null) {
	const selected = ref({ id: "d1", data: { def: nodeDef, bindings, params: {}, result: null, name: "block_1", foreach: null } })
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

describe("blockConfig: parameters that are not a JSON object (PB-12)", () => {
	for (const type of ["velociraptor_collect", "copilot_action"]) {
		it(`${type}: a list, a string, a number or broken JSON is flagged`, () => {
			for (const raw of ['[{"key":"a","value":"b"}]', '"x"', "5", "null", "{oops"]) {
				const { ctx } = stub(def(type), { hostname: "WS1", parameters: raw })
				const w = render(ctx)
				const note = w.find("[data-test=parameters-not-object]")
				expect(note.exists(), raw).toBe(true)
				expect(note.text()).toBe("Parameters are not a JSON object: the run refuses them.")
				w.unmount()
			}
		})

		it(`${type}: an object or a blank value says nothing`, () => {
			for (const raw of ['{"env": []}', "", "  "]) {
				const { ctx } = stub(def(type), { hostname: "WS1", parameters: raw })
				const w = render(ctx)
				expect(w.find("[data-test=parameters-not-object]").exists(), raw).toBe(false)
				w.unmount()
			}
		})
	}

	it("another block type is never flagged", () => {
		const { ctx } = stub(def("format"), { hostname: "WS1", parameters: "[1]" })
		const w = render(ctx)
		expect(w.find("[data-test=parameters-not-object]").exists()).toBe(false)
		w.unmount()
	})
})
