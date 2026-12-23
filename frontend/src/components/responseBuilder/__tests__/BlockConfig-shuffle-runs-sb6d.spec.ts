/**
 * SB-6D: "Recent runs of a Shuffle workflow" in Configure. The workflow is picked from every one of the customer's
 * workflows whatever its risk (risk shown as a tag, "Risk not checked" when it is a guess), none refused; picking one
 * writes its id and never changes the block type; the one it lists is marked. The workflow field itself is the
 * picker's, `limit` stays a field (the server's 1-10 options). The note says it runs nothing; a shared organization
 * says the server's text; a stored workflow the customer doesn't list says so; the Advanced tab refuses a for-each.
 * A Shuffle workflow read block with no workflow still refuses one that changes data (SH6 kept).
 */
import type { ShuffleData, ShuffleSourceState } from "../catalog"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { optionSelectOptions } from "../labels"
import { RUNS_IN_FOREACH_TEXT } from "../shuffleForeach"
import { RISK_UNCHECKED_HINT, RISK_UNCHECKED_RUN_HINT, RISK_UNCHECKED_TAG, RUNS_CHOSEN_WORD, RUNS_NOTE } from "../shuffleRuns"
import { CUSTOMER, SHARED, SHARED_WORKFLOWS, sharedStatus, shuffleData, shuffleDefs, workflowsAnswer } from "./fixtures/shuffle"
import { runsDef, runsSources } from "./fixtures/shuffleRuns"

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
	const d = [...shuffleDefs(), runsDef()].find(x => x.type === type)
	if (!d) throw new Error(`no def ${type}`)
	return d
}

function shuffleNode(type: string, bindings: Record<string, unknown>) {
	return { id: "s1", data: { def: defOf(type), bindings, params: {}, result: null, name: "", foreach: null } }
}

/** The catalogue as the builder holds it: the model and the Shuffle source (absent `sources`: not exposed). */
function catOf(state: Partial<ShuffleSourceState> = {}, opts: { sources?: boolean; customer?: string | null } = {}) {
	const sources = runsSources(state)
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

function runsNode(bindings: Record<string, unknown> = { workflow_id: "", limit: "" }) {
	return shuffleNode("shuffle_workflow_runs", bindings)
}

async function mounted(node: ReturnType<typeof shuffleNode>, cat = catOf()) {
	const s = stub(node, cat)
	const w = render(s.ctx)
	await flushPromises()
	return { w, ...s, cat }
}

describe("blockConfig: Recent runs of a Shuffle workflow (SB-6D)", () => {
	it("lists every workflow whatever its risk, none refused, each with its risk tag", async () => {
		const { w } = await mounted(runsNode())
		const pick = w.find("[data-test='shuffle-workflow-pick']")
		expect(pick.find(".rb-wf-label").text()).toBe("Which of this customer's workflows to list the runs of")
		const rows = pick.findAll(".rb-wf-row")
		expect(rows.map(r => r.attributes("data-wf")).sort()).toEqual(["wf-1", "wf-2"])
		for (const r of rows) {
			expect(r.attributes("disabled")).toBeUndefined()
			expect(r.find(".rb-wf-refusal").exists()).toBe(false)
		}
		const risks = Object.fromEntries(rows.map(r => [r.attributes("data-wf"), r.find(".rb-wf-risk").text()]))
		expect(risks["wf-1"]).toBe("Read")
		expect(risks["wf-2"]).toBe("Changes (needs approval)")
		w.unmount()
	})

	it("says when a workflow's risk wasn't checked", async () => {
		const wf = workflowsAnswer()
		wf.workflows[1] = { ...wf.workflows[1], risk_unchecked: true }
		const { w } = await mounted(runsNode(), catOf(withData({ workflows: wf })))
		const row = w.find(".rb-wf-row[data-wf='wf-2']")
		expect(row.find("[data-test='shuffle-risk-unchecked']").text()).toBe(RISK_UNCHECKED_TAG)
		expect(w.find(".rb-wf-row[data-wf='wf-1'] [data-test='shuffle-risk-unchecked']").exists()).toBe(false)
		w.unmount()
	})

	it("picking a workflow that changes data writes its id and keeps the block type", async () => {
		const { w, selected, setLiteral } = await mounted(runsNode())
		await w.find(".rb-wf-row[data-wf='wf-2']").trigger("click")
		expect(setLiteral).toHaveBeenCalledWith(selected.value, "workflow_id", "wf-2")
		expect(selected.value.data.bindings.workflow_id).toBe("wf-2")
		expect(selected.value.data.def.type).toBe("shuffle_workflow_runs")
		w.unmount()
	})

	it("marks the workflow it lists", async () => {
		const { w } = await mounted(runsNode({ workflow_id: "wf-2", limit: "" }))
		const current = w.find(".rb-wf-row[data-wf='wf-2']")
		expect(current.attributes("aria-pressed")).toBe("true")
		expect(current.classes()).toContain("on")
		expect(w.find(".rb-wf-row[data-wf='wf-1']").attributes("aria-pressed")).toBe("false")
		w.unmount()
	})

	it("the workflow is the picker's; limit stays a field; the note says it runs nothing", async () => {
		const { w, cat } = await mounted(runsNode({ workflow_id: "wf-1", limit: "" }))
		const fields = w.findAll(".bf-stub").map(f => f.attributes("data-input"))
		expect(fields).toContain("limit")
		expect(fields).not.toContain("workflow_id")
		expect(w.find("[data-test='shuffle-runs-note']").text()).toBe(RUNS_NOTE)
		expect(cat.load).toHaveBeenCalledWith("shuffle")
		w.unmount()
	})

	it("a shared organization shows the server's text", async () => {
		const refused = await mounted(runsNode(), catOf(withData({ status: sharedStatus(false), catalogue: null, workflows: null })))
		expect(refused.w.find("[data-test='shuffle-workflows-unread']").text()).toBe(SHARED)
		expect(refused.w.find(".rb-wf-row").exists()).toBe(false)
		refused.w.unmount()
		const usable = await mounted(
			runsNode(),
			catOf(withData({ status: sharedStatus(true), workflows: { success: true, message: SHARED_WORKFLOWS, workflows: [], shared: true } }))
		)
		expect(usable.w.find("[data-test='shuffle-workflows-unread']").text()).toBe(SHARED_WORKFLOWS)
		expect(usable.w.text()).not.toContain("lists no workflows")
		usable.w.unmount()
	})

	it("a stored workflow the customer doesn't list says so, once the list is read", async () => {
		const { w } = await mounted(runsNode({ workflow_id: "wf-gone", limit: "3" }))
		expect(w.find("[data-test='shuffle-runs-missing']").text()).toBe(`Workflow wf-gone isn't among ${CUSTOMER}'s Shuffle workflows`)
		expect(w.findAll(".rb-wf-row").every(r => r.attributes("aria-pressed") === "false")).toBe(true)
		w.unmount()
		const known = await mounted(runsNode({ workflow_id: "wf-1", limit: "" }))
		expect(known.w.find("[data-test='shuffle-runs-missing']").exists()).toBe(false)
		known.w.unmount()
	})

	it("the Advanced tab refuses a for-each with the server's text", async () => {
		const { w } = await mounted(runsNode())
		await openAdvanced(w)
		await nextTick()
		expect(w.text()).toContain(RUNS_IN_FOREACH_TEXT)
		expect(w.findAll("button").filter(b => b.text().includes("Choose a list to loop over"))).toHaveLength(0)
		w.unmount()
	})

	it("a Shuffle workflow read block with no workflow still refuses one that changes data (SH6)", async () => {
		const { w, setLiteral } = await mounted(shuffleNode("shuffle_workflow_read", { workflow_id: "", execution_argument: "" }))
		const change = w.find(".rb-wf-row[data-wf='wf-2']")
		expect(change.attributes("disabled")).toBeDefined()
		expect(change.attributes("aria-pressed")).toBeUndefined()
		await change.trigger("click")
		expect(setLiteral).not.toHaveBeenCalled()
		expect(w.find("[data-test='shuffle-runs-note']").exists()).toBe(false)
		w.unmount()
	})

	it("the chosen workflow is marked by a checkmark and a word, and named above the list", async () => {
		const { w } = await mounted(runsNode({ workflow_id: "wf-2", limit: "" }))
		const chosen = w.find(".rb-wf-row[data-wf='wf-2'] [data-test='shuffle-runs-selected']")
		expect(chosen.text()).toBe(RUNS_CHOSEN_WORD)
		expect(chosen.find(".icon-stub").attributes("data-icon")).toBe("carbon:checkmark")
		expect(w.find(".rb-wf-row[data-wf='wf-1'] [data-test='shuffle-runs-selected']").exists()).toBe(false)
		const name = w.find(".rb-wf-row[data-wf='wf-2'] .rb-wf-name").text()
		expect(w.find("[data-test='shuffle-runs-chosen']").text()).toBe(`Lists the runs of: ${name}`)
		w.unmount()
		const none = await mounted(runsNode())
		expect(none.w.find("[data-test='shuffle-runs-chosen']").exists()).toBe(false)
		expect(none.w.find("[data-test='shuffle-runs-selected']").exists()).toBe(false)
		none.w.unmount()
	})

	it("names the stored workflow while the customer's list isn't read (no customer, a failed listing)", async () => {
		const noCustomer = await mounted(runsNode({ workflow_id: "wf-1", limit: "" }), catOf({}, { customer: null }))
		expect(noCustomer.w.find("[data-test='shuffle-runs-chosen']").text()).toContain("wf-1")
		noCustomer.w.unmount()
		const failed = await mounted(
			runsNode({ workflow_id: "wf-9", limit: "" }),
			catOf(withData({ workflows: null, workflowsError: "Shuffle answered 502" }))
		)
		expect(failed.w.find("[data-test='shuffle-runs-chosen']").text()).toBe("Lists the runs of: wf-9")
		expect(failed.w.find("[data-test='shuffle-workflows-unread']").text()).toBe("The workflows couldn't be read: Shuffle answered 502")
		expect(failed.w.find(".rb-wf-row").exists()).toBe(false)
		failed.w.unmount()
		const byName = await mounted(runsNode({ workflow_id: "name:Enrich IP", limit: "" }), catOf({}, { customer: null }))
		expect(byName.w.find("[data-test='shuffle-runs-chosen']").text()).toBe("Lists the runs of: Enrich IP")
		byName.w.unmount()
	})

	it("limit is a select of the server's 1-10 labels, empty meaning 5", async () => {
		const { w } = await mounted(runsNode({ workflow_id: "wf-1", limit: "" }))
		const field = w.findAllComponents({ name: "BindingField" }).find(c => (c.props("input") as { name: string }).name === "limit")
		expect(field).toBeDefined()
		const input = field?.props("input") as { kind: string; options: string[]; option_labels: Record<string, string>; placeholder: string }
		expect(input.kind).toBe("select")
		expect(input.placeholder).toBe("5")
		const labels = optionSelectOptions(input.options, input.option_labels).map(o => o.label)
		expect(labels[0]).toBe("The last run")
		expect(labels[4]).toBe("The last 5 runs")
		expect(labels[9]).toBe("The last 10 runs")
		expect(labels).toHaveLength(10)
		w.unmount()
	})

	it("a risk that wasn't checked never says 'runs nothing' on a block that runs the workflow (SH6)", async () => {
		const wf = workflowsAnswer()
		wf.workflows[0] = { ...wf.workflows[0], risk_unchecked: true }
		const read = await mounted(
			shuffleNode("shuffle_workflow_read", { workflow_id: "", execution_argument: "" }),
			catOf(withData({ workflows: wf }))
		)
		const tag = read.w.find(".rb-wf-row[data-wf='wf-1'] [data-test='shuffle-risk-unchecked']")
		expect(tag.text()).toBe(RISK_UNCHECKED_TAG)
		expect(tag.attributes("title")).toBe(RISK_UNCHECKED_RUN_HINT)
		expect(read.w.html()).not.toContain("runs nothing")
		read.w.unmount()
		const runs = await mounted(runsNode(), catOf(withData({ workflows: wf })))
		expect(runs.w.find(".rb-wf-row[data-wf='wf-1'] [data-test='shuffle-risk-unchecked']").attributes("title")).toBe(RISK_UNCHECKED_HINT)
		runs.w.unmount()
	})
})
