/**
 * SB-1D: Shuffle blocks in Configure for a customer whose Shuffle organization is shared with another customer
 * (SB-1). Refused: a placed action says the server's fixed text (never "Not available: ..."), and a workflow block's
 * prompt says it with no "Try again" (asking again gives the same answer). Opt-in mode
 * (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG): the workflows the server left unlisted say why, never "lists no workflows",
 * and the Runner field says why only Shuffle Cloud runners are listed, and no credential is promised as "the only
 * saved one" (the server refuses an empty one there).
 */
import type { ShuffleData, ShuffleSourceState } from "../catalog"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { ORG_FAMILY_UNKNOWN, SHARED_ORG_CREDENTIAL } from "../shuffle"
import {
	CUSTOMER,
	environmentsAnswer,
	SHARED,
	SHARED_ALLOWED,
	SHARED_WORKFLOWS,
	sharedStatus,
	shuffleData,
	shuffleDefs,
	shuffleSources,
	statusAnswer
} from "./fixtures/shuffle"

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

function shuffleNode(type: string, bindings: Record<string, unknown>) {
	return { id: "s1", data: { def: defOf(type), bindings, params: {}, result: null, name: "", foreach: null } }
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

/** The refused org as useCatalog keeps it: the status only. */
function refused(): Partial<ShuffleSourceState> {
	return withData({ status: sharedStatus(), catalogue: null, workflows: null, environments: null })
}

describe("blockConfig: a refused shared Shuffle org (SB-1D)", () => {
	it("a placed Shuffle action says the fixed text, never 'Not available:'", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, catOf(refused()))
		const w = render(ctx)
		await flushPromises()
		const line = w.find("[data-test='shuffle-unavailable']")
		expect(line.text()).toBe(SHARED)
		expect(w.text()).not.toContain("Not available:")
		w.unmount()
	})

	it("a workflow block with no workflow says the fixed text, with no Try again", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "", execution_argument: "" })
		const { ctx } = stub(node, catOf(refused()))
		const w = render(ctx)
		await flushPromises()
		const pick = w.find("[data-test='shuffle-workflow-pick']")
		expect(pick.find("[data-test='shuffle-workflows-unread']").text()).toBe(SHARED)
		expect(pick.find("[data-test='shuffle-workflows-retry']").exists()).toBe(false)
		expect(pick.text()).not.toContain("lists no workflows")
		w.unmount()
	})
})

describe("blockConfig: a shared org used under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG (SB-1D)", () => {
	function allowed(over: Partial<ShuffleData> = {}): Partial<ShuffleSourceState> {
		return withData({
			status: sharedStatus(true),
			workflows: { success: true, message: SHARED_WORKFLOWS, workflows: [], shared: true },
			environments: { ...environmentsAnswer(), environments: [{ name: "Cloud", type: "cloud", online: true, default: true }], shared: true },
			...over
		})
	}

	it("the workflow prompt says why none is listed, never 'lists no workflows'", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "", execution_argument: "" })
		const { ctx } = stub(node, catOf(allowed()))
		const w = render(ctx)
		await flushPromises()
		const pick = w.find("[data-test='shuffle-workflow-pick']")
		expect(pick.find("[data-test='shuffle-workflows-unread']").text()).toBe(SHARED_WORKFLOWS)
		expect(pick.text()).not.toContain("lists no workflows")
		expect(pick.find("[data-test='shuffle-workflows-retry']").exists()).toBe(false)
		w.unmount()
	})

	it("a named workflow says the same, never 'isn't among the workflows'", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "wf-9", execution_argument: "" })
		const { ctx } = stub(node, catOf(allowed()))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe(SHARED_WORKFLOWS)
		expect(w.text()).not.toContain("isn't among")
		w.unmount()
	})

	it("the Runner field says why only Shuffle Cloud runners are listed", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "", environment: "" })
		const { ctx } = stub(node, catOf(allowed()))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-runner']").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-runner-shared']").text()).toBe(SHARED_ALLOWED)
		w.unmount()
	})

	it("an unshared org shows no shared runner line", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "", environment: "" })
		const { ctx } = stub(node, catOf(withData({ environments: environmentsAnswer() })))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-runner']").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-runner-shared']").exists()).toBe(false)
		w.unmount()
	})

	it("an app's only saved credential is never promised: the server's rule says one must be picked", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "", environment: "" })
		const { ctx } = stub(node, catOf(allowed()))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-credential-autopick']").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-credential-shared']").text()).toBe(SHARED_ORG_CREDENTIAL)
		expect(w.text()).not.toContain("Left empty, the launch uses")
		w.unmount()
	})

	it("a picked credential needs no such line", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "cred-1", arguments: "", environment: "" })
		const { ctx } = stub(node, catOf(allowed()))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-credential-shared']").exists()).toBe(false)
		w.unmount()
	})

	it("an unshared org keeps its own credential help, with no shared line", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "", environment: "" })
		const { ctx } = stub(node, catOf(withData({ environments: environmentsAnswer() })))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-credential-shared']").exists()).toBe(false)
		w.unmount()
	})
})

describe("blockConfig: Shuffle couldn't confirm the org's sub-organizations (SB-14D)", () => {
	function unconfirmed(): Partial<ShuffleSourceState> {
		return withData({ status: statusAnswer(false, ORG_FAMILY_UNKNOWN), catalogue: null, workflows: null, environments: null })
	}

	it("a workflow block says the server's text as the unread reason, with Retry offered", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "", execution_argument: "" })
		const cat = catOf(unconfirmed())
		const { ctx } = stub(node, cat)
		const w = render(ctx)
		await flushPromises()
		const pick = w.find("[data-test='shuffle-workflow-pick']")
		expect(pick.find("[data-test='shuffle-workflows-unread']").text()).toBe(ORG_FAMILY_UNKNOWN)
		const retry = pick.find("[data-test='shuffle-workflows-retry']")
		expect(retry.exists()).toBe(true)
		expect(pick.text()).not.toContain("Not available")
		expect(pick.text()).not.toContain("lists no workflows")
		await retry.trigger("click")
		expect(cat.load).toHaveBeenCalledWith("shuffle", true)
		w.unmount()
	})

	it("a placed action says the server's text, never 'Not available:'", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, catOf(unconfirmed()))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe(ORG_FAMILY_UNKNOWN)
		expect(w.text()).not.toContain("Not available:")
		w.unmount()
	})
})
