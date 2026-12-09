/**
 * SH4: a Shuffle block's Configure pane. The Runner select lists the customer's runners (Automatic first, each in
 * words: Cloud or On-prem, Online, Offline or State unknown) and writes the `environment` literal; an offline runner
 * is warned of; a bound runner keeps its raw editor; no picker when the block type has no `environment`. A workflow
 * block shows its steps with their risk, and every Shuffle block says when Shuffle is refusing runs.
 */
import type { ShuffleSourceState } from "../catalog"
import { flushPromises, mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { AUTOMATIC_RUNNER } from "../shuffle"
import { CUSTOMER, environmentsAnswer, shuffleData, shuffleDefs, shuffleSources, shuffleState, statusAnswer, workflowsWithSteps } from "./fixtures/shuffle"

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

function shuffleNode(type: string, bindings: Record<string, unknown>, params: Record<string, string> = {}) {
	return { id: "s1", data: { def: defOf(type), bindings, params, result: null, name: "", foreach: null } }
}

function stub(node: ReturnType<typeof shuffleNode>, over: Record<string, unknown> = {}) {
	const selected = ref(node)
	const load = vi.fn()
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
		cat: { model: ref(buildCatalog(shuffleSources())), shuffleCustomer: ref(CUSTOMER), load },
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
		removeEdgeById: vi.fn(),
		...over
	}
	return { ctx, selected, load, setLiteral }
}

function render(ctx: Record<string, unknown>) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

function catWith(state: Partial<ShuffleSourceState> = {}) {
	const st = shuffleState({ data: shuffleData(CUSTOMER, { environments: environmentsAnswer(), workflows: workflowsWithSteps() }), ...state })
	const sources = shuffleSources(st, { environment: true })
	return { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref(CUSTOMER), load: vi.fn() }
}

function runnerSelect(w: ReturnType<typeof render>) {
	return w.find("[data-test='shuffle-runner']").findComponent(NSelect)
}

function boundInputs(w: ReturnType<typeof render>): string[] {
	return w.findAll(".bf-stub").map(b => b.attributes("data-input") || "")
}

const ACTION = { app_id: "app-thehive", action: "delete_case", credential_id: "", arguments: "{\"case_id\":\"7\"}" }

describe("blockConfig: the Shuffle runner (SH4)", () => {
	it("lists Automatic first, then the customer's runners in words, and writes the environment literal", async () => {
		const { ctx, selected } = stub(shuffleNode("shuffle_action_change", { ...ACTION, environment: "" }), { cat: catWith() })
		const w = render(ctx)
		await flushPromises()
		const sel = runnerSelect(w)
		expect(sel.exists()).toBe(true)
		const options = sel.props("options") as { label: string; value: string }[]
		expect(options.map(o => o.label)).toEqual([
			AUTOMATIC_RUNNER,
			"Cloud · Cloud · Online · default",
			"onprem-1 · On-prem · Offline",
			"edge · On-prem · State unknown"
		])
		expect(sel.props("value")).toBe("")
		// each runner's state is a word beside its icon too
		expect(w.find("[data-test='shuffle-runner']").text()).toContain("onprem-1 · On-prem · Offline")
		sel.vm.$emit("update:value", "onprem-1")
		await flushPromises()
		expect(selected.value.data.bindings.environment).toBe("onprem-1")
		expect(w.find("[data-test='shuffle-runner-warning']").text()).toBe("onprem-1 is offline: a run on it fails until it is back online")
		runnerSelect(w).vm.$emit("update:value", "")
		await flushPromises()
		expect(selected.value.data.bindings.environment).toBe("")
		expect(w.find("[data-test='shuffle-runner-warning']").exists()).toBe(false)
		// the literal runner is the picker's: no raw editor for it
		expect(boundInputs(w)).not.toContain("environment")
		w.unmount()
	})

	it("says when the runners couldn't be listed; Automatic still works", async () => {
		const data = shuffleData(CUSTOMER, { environments: null, environmentsError: "Shuffle answered 502" })
		const { ctx } = stub(shuffleNode("shuffle_action_change", { ...ACTION, environment: "" }), { cat: catWith({ data }) })
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-runner-error']").text()).toContain("Runners couldn't be listed: Shuffle answered 502. Automatic still works.")
		expect((runnerSelect(w).props("options") as unknown[]).length).toBe(1)
		w.unmount()
	})

	it("keeps the raw editor for a runner bound to a block output", async () => {
		const { ctx } = stub(shuffleNode("shuffle_action_change", { ...ACTION, environment: { node: "x", path: "env" } }), { cat: catWith() })
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-runner']").exists()).toBe(false)
		expect(boundInputs(w)).toContain("environment")
		w.unmount()
	})

	it("offers no runner when the block type declares no environment input", async () => {
		const plain = shuffleDefs().find(d => d.type === "shuffle_action_change")
		if (!plain) throw new Error("no def")
		const node = shuffleNode("shuffle_action_change", ACTION)
		node.data.def = plain
		const { ctx } = stub(node, { cat: catWith() })
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-runner']").exists()).toBe(false)
		w.unmount()
	})
})

describe("blockConfig: a workflow's steps and runs blocked (SH4)", () => {
	it("shows a workflow's steps with app · action and their risk words", async () => {
		const { ctx } = stub(shuffleNode("shuffle_workflow_read", { workflow_id: "wf-1", execution_argument: "" }), { cat: catWith() })
		const w = render(ctx)
		await flushPromises()
		const steps = w.find("[data-test='shuffle-steps']")
		expect(steps.exists()).toBe(true)
		expect(steps.text()).toContain("What this workflow runs · 3 steps")
		expect(steps.text()).toContain("Look up IP")
		expect(steps.text()).toContain("OpenCTI · search")
		expect(steps.text()).toContain("Read")
		expect(steps.text()).toContain("Writes")
		expect(steps.text()).toContain("Changes (needs approval)")
		w.unmount()
	})

	it("says Shuffle is refusing runs, with its reason, on a Shuffle block only while the status says so", async () => {
		const data = shuffleData(CUSTOMER, { status: statusAnswer(true, null, { runs_blocked: true, runs_blocked_reason: "Shuffle's <b>org</b> is paused" }) })
		const { ctx } = stub(shuffleNode("shuffle_action_change", { ...ACTION, environment: "" }), { cat: catWith({ data }) })
		const w = render(ctx)
		await flushPromises()
		const banner = w.find("[data-test='shuffle-runs-blocked']")
		expect(banner.text()).toContain("Shuffle is refusing runs: Shuffle's <b>org</b> is paused")
		expect(banner.find("b").exists()).toBe(false)
		expect(banner.text()).toContain("Blocks can still be placed")
		w.unmount()
		const plain = stub(shuffleNode("shuffle_action_change", { ...ACTION, environment: "" }), { cat: catWith() })
		const w2 = render(plain.ctx)
		await flushPromises()
		expect(w2.find("[data-test='shuffle-runs-blocked']").exists()).toBe(false)
		w2.unmount()
	})
})
