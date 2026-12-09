/**
 * RB-17D: Configure hands the chosen Shuffle action's `destination_inputs` to the BindingField of each argument bound on
 * its own, so fetched data bound to a destination `arg.<name>` is warned about while building, in the engine's words;
 * an optional bound argument stays shown when the optional rows are folded away, so its warning is never hidden.
 */
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { destinationRefusalText } from "../datapaths"
import { CUSTOMER, shuffleDefs, shuffleSources } from "./fixtures/shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../AppsBrowser.vue", () => ({ default: defineComponent({ name: "AppsBrowser", setup: () => () => h("div") }) }))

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
	label: "VirusTotal",
	category: "enrichment",
	description: "",
	inputs: [],
	required_scopes: [],
	output_kind: "generic",
	risk: "read",
	taint: "untrusted"
}

/** The catalogue with get_case taking `case_id` (required), eight optional fillers and `url`, a destination input. */
function model(many: boolean) {
	const sources = shuffleSources()
	const action = sources.shuffle?.data?.catalogue?.apps?.[0]?.actions?.find(a => a.name === "get_case")
	if (!action) throw new Error("fixture")
	const properties: Record<string, { type: string }> = { case_id: { type: "string" }, url: { type: "string" } }
	const fillers = many ? 8 : 0
	for (let i = 1; i <= fillers; i++) properties[`opt${i}`] = { type: "string" }
	action.input_schema = { type: "object", properties, required: ["case_id"] }
	action.destination_inputs = ["url"]
	return buildCatalog(sources)
}

function readDef(): PlaybookNodeType {
	const d = shuffleDefs().find(x => x.type === "shuffle_action_read")
	if (!d) throw new Error("no def")
	return { ...d, refuses_untrusted_destinations: true }
}

function render(bindings: Record<string, PlaybookBinding>, many = false) {
	const vt = { id: "vt", type: "playbook", position: { x: 0, y: 0 }, data: { def: VT_DEF, bindings: {}, params: {}, result: null, name: "", foreach: null } }
	const sh = {
		id: "s1",
		type: "playbook",
		position: { x: 0, y: 0 },
		data: { def: readDef(), bindings: { app_id: "app-thehive", action: "get_case", credential_id: "", arguments: "{}", ...bindings }, params: {}, result: null, name: "", foreach: null }
	}
	const selected = ref(sh)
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
		nodes: computed(() => [vt, selected.value]),
		edges: ref([]),
		customerCode: ref(CUSTOMER),
		runStatus: ref(null),
		cat: { model: ref(model(many)), shuffleCustomer: ref(CUSTOMER), load: vi.fn(), blockTrustedPaths: ref(["block_status"]) },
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
		removeEdgeById: vi.fn(),
		// BindingField's own context
		ENTITY_TYPES: [{ key: "url", label: "URL", placeholder: "url" }],
		entities: {},
		nodeLabels: ref({ vt: "virustotal_reputation_1" }),
		bindingSelectValue: (_n: unknown, name: string) => {
			const b = selected.value.data.bindings[name as keyof typeof selected.value.data.bindings] as unknown
			return b && typeof b === "object" && "node" in b ? `__node__:${String((b as { node: string }).node)}` : "__literal__"
		},
		bindingOptions: () => [{ key: "__nodes__", children: [{ label: "Output of vt", value: "__node__:vt" }] }],
		onBindSelect: vi.fn(),
		literalValue: () => "",
		nodeRefPath: () => "data.url",
		setNodeRefPath: vi.fn(),
		itemRefPath: () => "",
		setItemRefPath: vi.fn()
	}
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

function paramRow(w: ReturnType<typeof render>, name: string) {
	return w.findAll(".rb-param").find(r => r.find(".rb-param-name").text() === name) ?? null
}

describe("configure passes the action's destination_inputs to BindingField (RB-17D)", () => {
	it("warns on fetched data bound to a destination argument, in executor.py's words", async () => {
		const w = render({ "arg.url": { node: "vt", path: "data.url" } })
		await flushPromises()
		const warn = paramRow(w, "url")?.find('[data-test="bf-destination-refusal"]')
		expect(warn?.exists()).toBe(true)
		expect(warn?.text()).toContain(destinationRefusalText("arg.url"))
		w.unmount()
	})

	it("says nothing for fetched data bound to an argument that isn't a destination", async () => {
		const w = render({ "arg.case_id": { node: "vt", path: "data.url" } })
		await flushPromises()
		expect(paramRow(w, "case_id")?.find(".rb-bf-warn, [data-test=bf-destination-refusal]").exists() ?? false).toBe(false)
		expect(w.find('[data-test="bf-destination-refusal"]').exists()).toBe(false)
		w.unmount()
	})

	it("keeps a bound optional argument, and its warning, shown when the optional rows are folded", async () => {
		const w = render({ "arg.url": { node: "vt", path: "data.url" } }, true)
		await flushPromises()
		// folded: the required row and the bound optional one only
		expect(paramRow(w, "opt1")).toBeNull()
		expect(paramRow(w, "case_id")).not.toBeNull()
		expect(paramRow(w, "url")?.find('[data-test="bf-destination-refusal"]').exists()).toBe(true)
		const toggle = w.findAll("button").find(b => b.text().startsWith("Show optional"))
		expect(toggle?.text()).toContain("(8)")
		w.unmount()
	})
})
