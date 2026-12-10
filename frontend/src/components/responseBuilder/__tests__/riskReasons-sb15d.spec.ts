/**
 * SB-15D: a Shuffle workflow's `risk_reasons` (SB-15's User Input reason among them) explain its "Needs approval":
 * the catalogue keeps each line (non-strings dropped), and the workflow picker rows and the action card in Configure,
 * the action's documentation and its Apps & Actions row each show them under "Why it needs approval", as text.
 */
import type { CatalogEntry, ShuffleData, ShuffleSourceState } from "../catalog"
import type { ShuffleWorkflowsResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import ActionDoc from "../ActionDoc.vue"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import CatalogRow from "../CatalogRow.vue"
import { RISK_REASON_USER_INPUT } from "../shuffleWaiting"
import { CUSTOMER, shuffleData, shuffleDefs, shuffleSources, WF_CHANGE_KEY, workflowsAnswer } from "./fixtures/shuffle"

vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../AppsBrowser.vue", () => ({
	default: defineComponent({
		name: "AppsBrowser",
		props: { catalog: { type: Object, default: null }, density: String, pick: Boolean, scopeAppId: { type: String, default: null } },
		emits: ["pick", "add"],
		setup: () => () => h("div", { class: "appsbrowser-stub" })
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

const HOSTILE = `<img src=x onerror="alert(1)">`

/** wf-2 ("Block on firewall", a change) carries SB-15's User Input reason, a hostile line and a non-string. */
function workflowsWithReasons(): ShuffleWorkflowsResponse {
	const wf = workflowsAnswer()
	const reasons: unknown[] = [RISK_REASON_USER_INPUT, HOSTILE, 7, ""]
	wf.workflows[1] = { ...wf.workflows[1], risk_reasons: reasons as string[] }
	return wf
}

function stateWith(over: Partial<ShuffleData>): Partial<ShuffleSourceState> {
	return { data: shuffleData(CUSTOMER, over) }
}

function catOf() {
	const sources = shuffleSources(stateWith({ workflows: workflowsWithReasons() }))
	return { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref<string | null>(CUSTOMER), load: vi.fn() }
}

function changeEntry(): CatalogEntry {
	const e = catOf().model.value.byKey.get(WF_CHANGE_KEY)
	if (!e) throw new Error("no workflow entry")
	return e
}

function defOf(type: string) {
	const d = shuffleDefs().find(x => x.type === type)
	if (!d) throw new Error(`no def ${type}`)
	return d
}

function stub(bindings: Record<string, unknown>) {
	const selected = ref({ id: "s1", data: { def: defOf("shuffle_workflow_change"), bindings, params: {}, result: null, name: "", foreach: null } })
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
		cat: catOf(),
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
	return ctx
}

function expectReasons(el: { text: () => string; find: (s: string) => { exists: () => boolean } }) {
	expect(el.text()).toContain("Why it needs approval")
	expect(el.text()).toContain(RISK_REASON_USER_INPUT)
	expect(el.text()).toContain("<img src=x")
	expect(el.find("img").exists()).toBe(false)
}

describe("risk reasons in the catalogue (SB-15D)", () => {
	it("keeps each reason line, drops non-strings and blanks", () => {
		expect(changeEntry().meta.shuffle?.riskReasons).toEqual([RISK_REASON_USER_INPUT, HOSTILE])
		const read = catOf().model.value.byKey.get(`shuffle:${CUSTOMER}:workflow:wf-1`)
		expect(read?.meta.shuffle?.riskReasons).toEqual([])
	})
})

describe("risk reasons where a workflow is chosen or read (SB-15D)", () => {
	it("the Configure workflow picker's row shows them as text", async () => {
		const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: stub({ workflow_id: "", execution_argument: "" }) } }, attachTo: document.body })
		await flushPromises()
		const row = w.find("[data-wf='wf-2']")
		expect(row.exists()).toBe(true)
		expectReasons(row.find("[data-test='shuffle-risk-reasons']"))
		expect(w.find("[data-wf='wf-1'] [data-test='shuffle-risk-reasons']").exists()).toBe(false)
		w.unmount()
	})

	it("the action card in Configure shows them as text", async () => {
		const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: stub({ workflow_id: "wf-2", execution_argument: "" }) } }, attachTo: document.body })
		await flushPromises()
		const reasons = w.find("[data-test='shuffle-risk-reasons']")
		expect(reasons.exists()).toBe(true)
		expectReasons(reasons)
		expect(reasons.findAll("li").map(li => li.text())).toEqual([RISK_REASON_USER_INPUT, HOSTILE])
		w.unmount()
	})

	it("the action's documentation shows them as text", () => {
		const m = catOf().model.value
		const entry = changeEntry()
		const app = m.apps.find(a => a.id === entry.appId)
		if (!app) throw new Error("no app")
		const w = mount(ActionDoc, { props: { entry, app } })
		// its own titled section, like the others: an h3 the section is labelled by, the list without a second title
		const section = w.find("[data-test='doc-risk-reasons']")
		expect(section.exists()).toBe(true)
		expectReasons(section)
		const h3 = section.find("h3")
		expect(h3.text()).toBe("Why it needs approval")
		expect(section.attributes("aria-labelledby")).toBe(h3.attributes("id"))
		const reasons = section.find("[data-test='shuffle-risk-reasons']")
		expect(reasons.exists()).toBe(true)
		expect(reasons.text()).not.toContain("Why it needs approval")
		expect(reasons.findAll("li").map(li => li.text())).toEqual([RISK_REASON_USER_INPUT, HOSTILE])
	})

	it("the Apps & Actions row shows them, without opening anything", () => {
		const entry = changeEntry()
		const w = mount(CatalogRow, { props: { row: { kind: "entry", key: entry.key, entry, appId: entry.appId, pinned: false } } })
		const reasons = w.find("[data-test='shuffle-risk-reasons']")
		expect(reasons.exists()).toBe(true)
		expectReasons(reasons)
	})
})
