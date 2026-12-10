/**
 * DE-7 in the block config panel: the header reads the block as a sentence, and a Decision's Configure tab says where
 * its branches lead ("True → tag_alert_1 · False → not connected", a dot beside each word) with the hint to drag from
 * the handle while one is empty. Built on a context without `entities` or `nodeLabels`, as older panels' stubs are.
 */
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { END_ID } from "../graphView"
import { COMMENT, DECISION, FILTER } from "./fixtures/logicBlocks"
import { categorySources, CUSTOMER } from "./fixtures/shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: props => () => h("i", { "data-icon": props.name }) })
}))
vi.mock("../AppsBrowser.vue", () => ({
	default: defineComponent({ name: "AppsBrowser", props: { catalog: { type: Object, default: null } }, setup: () => () => h("div") })
}))
vi.mock("../BindingField.vue", () => ({
	default: defineComponent({
		name: "BindingField",
		props: { input: { type: Object, required: true }, node: Object, pickers: Object },
		setup: props => () => h("div", { "class": "bf-stub", "data-input": (props.input as { name: string }).name })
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

interface Edge { id: string; source: string; target: string; branch?: string }

function stub(def: PlaybookNodeType, bindings: Record<string, unknown>, outgoing: Edge[] = []) {
	const sources = categorySources()
	const selected = ref({ id: "d1", data: { def, bindings, params: {}, result: null, name: "decision_1", foreach: null } })
	const others = [
		{ id: "vt", data: { def: { ...COMMENT, type: "virustotal_ip", label: "VirusTotal" }, bindings: {}, params: {}, result: null, name: "vt_1", foreach: null } },
		{ id: "tag", data: { def: COMMENT, bindings: {}, params: {}, result: null, name: "tag_alert_1", foreach: null } }
	]
	const names: Record<string, string> = { d1: "decision_1", vt: "vt_1", tag: "tag_alert_1" }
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
		nodes: computed(() => [selected.value, ...others]),
		edges: ref(outgoing),
		customerCode: ref(CUSTOMER),
		runStatus: ref(null),
		cat: { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref<string | null>(CUSTOMER), load: vi.fn() },
		blockRef: (id: string) => names[id] ?? id,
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
		outgoingEdges: () => outgoing,
		setEdgeBranch: vi.fn(),
		EDGE_BRANCH_OPTIONS: [{ label: "always (plain)", value: "__none__" }],
		removeEdgeById: vi.fn()
	}
	return ctx
}

function render(ctx: Record<string, unknown>) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

const MALICIOUS = { value: { node: "vt", path: "last_analysis_stats.malicious" }, operator: "greater_than", compare: "0" }

describe("de-7 BlockConfig header sentence", () => {
	it("reads a Decision as a sentence, block names from the canvas", () => {
		const w = render(stub(DECISION, MALICIOUS))
		const line = w.find("[data-test=cfg-sentence]")
		expect(line.text()).toBe("If vt_1 · last_analysis_stats.malicious is greater than “0”")
		expect(line.find("[data-test=block-sentence]").classes()).toContain("rb-sent--panel")
		w.unmount()
	})

	it("reads a Filter too, and a non-logic block has none", () => {
		const f = render(stub(FILTER, { source: { node: "vt", path: "events" }, field: "agent_name", operator: "contains", compare: "ws-" }))
		expect(f.find("[data-test=cfg-sentence]").text()).toBe("Keep items of vt_1 · events where agent_name contains “ws-”")
		f.unmount()
		const c = render(stub(COMMENT, { body: "hi" }))
		expect(c.find("[data-test=cfg-sentence]").exists()).toBe(false)
		c.unmount()
	})
})

describe("de-7 BlockConfig Branches line", () => {
	it("true leads to its blocks, false says it is not connected, with the drag hint", () => {
		const w = render(stub(DECISION, MALICIOUS, [{ id: "e1", source: "d1", target: "tag", branch: "true" }]))
		const line = w.find("[data-test=cfg-branches]")
		expect(line.exists()).toBe(true)
		const groups = line.findAll(".rb-br-group")
		expect(groups.map(g => g.attributes("data-branch"))).toEqual(["true", "false"])
		expect(groups[0].text()).toBe("True → tag_alert_1")
		expect(groups[1].text()).toBe("False → not connected")
		expect(groups[0].find(".rb-br-dot--true").exists()).toBe(true)
		expect(groups[1].find(".rb-br-dot--false").exists()).toBe(true)
		expect(line.find("[data-test=cfg-branches-hint]").text()).toBe("Drag from the True / False handle")
		// the whole line reads with its separators, as copied or read aloud
		expect(line.element.textContent?.replace("Drag from the True / False handle", "")).toBe("Branches: True → tag_alert_1 · False → not connected")
		w.unmount()
	})

	it("both branches connected: no hint; End reads End; failure and plain edges get their own groups", () => {
		const w = render(
			stub(DECISION, MALICIOUS, [
				{ id: "e1", source: "d1", target: "tag", branch: "true" },
				{ id: "e2", source: "d1", target: "vt", branch: "true" },
				{ id: "e3", source: "d1", target: END_ID, branch: "false" },
				{ id: "e4", source: "d1", target: "vt", branch: "failure" },
				{ id: "e5", source: "d1", target: "tag" }
			])
		)
		const line = w.find("[data-test=cfg-branches]")
		expect(line.findAll(".rb-br-group").map(g => g.text())).toEqual([
			"True → tag_alert_1, vt_1",
			"False → End",
			"On failure → vt_1",
			"Plain (runs when met) → tag_alert_1"
		])
		expect(line.findAll(".rb-br-between").map(s => s.text())).toEqual(["·", "·", "·"])
		expect(line.find("[data-test=cfg-branches-hint]").exists()).toBe(false)
		w.unmount()
	})

	it("is not shown for a block that isn't a Decision", () => {
		const w = render(stub(FILTER, { source: { node: "vt", path: "events" }, operator: "is_present" }, [{ id: "e1", source: "d1", target: "tag" }]))
		expect(w.find("[data-test=cfg-branches]").exists()).toBe(false)
		w.unmount()
	})
})
