import type { ShuffleData, ShuffleSourceState } from "../catalog"
/**
 * SB-3D: the recovery card on a top-level Shuffle block in BlockConfig. A Shuffle block whose own result is an error
 * the server offers to check in Shuffle (`can_check_shuffle`) shows "Check in Shuffle"; a Shuffle error without the
 * flag or a check's note, and a non-Shuffle block's error, show no recovery card.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { SHUFFLE_CHECK_LABEL } from "../shuffle"
import { CUSTOMER, shuffleData, shuffleDefs, shuffleSources } from "./fixtures/shuffle"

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
	return { id: "s1", data: { def, bindings, params: {}, result, name: "", foreach: null } }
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

function errorRun(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "s1", node_type: "shuffle_action_write", status: "error", summary: "", data: { may_have_run: true, timed_out: true }, ...over }
}

function withResult(type: string, result: PlaybookNodeRun) {
	return shuffleNode(type, { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "" }, result)
}

function checkButton(w: ReturnType<typeof render>) {
	return w.findAll("button").find(b => b.text().includes(SHUFFLE_CHECK_LABEL))
}

describe("blockConfig: Check in Shuffle on a top-level error block (SB-3D)", () => {
	it("a Shuffle block whose error the server offers to check shows the card with the button", async () => {
		const checkShuffle = vi.fn()
		const node = withResult("shuffle_action_write", errorRun({ can_check_shuffle: true }))
		const { ctx } = stub(node, catOf(withData({})))
		ctx.checkShuffle = checkShuffle
		ctx.deciding = ref(null)
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-recovery").exists()).toBe(true)
		const btn = checkButton(w)
		expect(btn).toBeDefined()
		await btn?.trigger("click")
		expect(checkShuffle).toHaveBeenCalledWith("s1")
		w.unmount()
	})

	it("a Shuffle error without the flag or a note shows no recovery card", async () => {
		const node = withResult("shuffle_action_write", errorRun())
		const { ctx } = stub(node, catOf(withData({})))
		ctx.shuffleCheckNote = () => null
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-recovery").exists()).toBe(false)
		expect(checkButton(w)).toBeUndefined()
		w.unmount()
	})

	it("a non-Shuffle block's error shows no recovery card, even with the flag", async () => {
		const { app: _app, ...base } = defOf("shuffle_action_write")
		const formatDef = { ...base, type: "format", label: "Format", output_kind: "text", risk: "read" as const }
		const node = shuffleNode("format", {}, errorRun({ node_type: "format", can_check_shuffle: true }), formatDef)
		const { ctx } = stub(node, catOf(withData({})))
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-recovery").exists()).toBe(false)
		expect(checkButton(w)).toBeUndefined()
		w.unmount()
	})
})
