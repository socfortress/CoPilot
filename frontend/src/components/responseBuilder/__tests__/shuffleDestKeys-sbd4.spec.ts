/**
 * SBD-4: a Shuffle workflow listing's `dest_keys` (CoPilot's argument keys its steps send to an address, recipient, URL
 * or header), `whole_argument_to_destination` and `risk_unchecked` reach the workflow picker in Configure, the chosen
 * workflow's card, its Apps & Actions row and its documentation: the keys under DEST_KEYS_LABEL, each as text
 * in a <bdi> (never markup, never cut), a plain warning when the whole argument is sent, and "Risk not checked".
 */
import type { CatalogEntry } from "../catalog"
import type { ShuffleWorkflowsResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import ActionDoc from "../ActionDoc.vue"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog, entryBadges } from "../catalog"
import CatalogRow from "../CatalogRow.vue"
import { DEST_KEYS_CAP_TEXT, DEST_KEYS_LABEL, destKeyRoute, MAX_FLOW_ROUTES, ROUTES_LABEL, WHOLE_ARGUMENT_NO_KEYS_TEXT, WHOLE_ARGUMENT_TEXT } from "../shuffle"
import { RISK_UNCHECKED_RUN_HINT, RISK_UNCHECKED_TAG } from "../shuffleRuns"
import { CUSTOMER, shuffleData, shuffleDefs, shuffleSources, WF_CHANGE_KEY, workflowsAnswer } from "./fixtures/shuffle"
import { RUNS_TYPE, runsDef } from "./fixtures/shuffleRuns"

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
const KEY_A = "ip"
const KEY_B = "body.recipient"

type WfOver = Record<string, unknown>

/** wf-2 ("Block on firewall", a change): two keys (one hostile), a non-string and a blank, the whole argument too. */
const WITH_KEYS: WfOver = { dest_keys: [KEY_A, HOSTILE, 7, "", KEY_B], whole_argument_to_destination: true, risk_unchecked: true }

function workflowsWith(over: WfOver): ShuffleWorkflowsResponse {
	const wf = workflowsAnswer()
	wf.workflows[1] = { ...wf.workflows[1], ...over }
	return wf
}

function catOf(over: WfOver = WITH_KEYS) {
	const sources = shuffleSources({ data: shuffleData(CUSTOMER, { workflows: workflowsWith(over) }) })
	return { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref<string | null>(CUSTOMER), load: vi.fn() }
}

function entryOf(over: WfOver = WITH_KEYS, key = WF_CHANGE_KEY): CatalogEntry {
	const e = catOf(over).model.value.byKey.get(key)
	if (!e) throw new Error("no workflow entry")
	return e
}

function docOf(entry: CatalogEntry, over: WfOver = WITH_KEYS) {
	const app = catOf(over).model.value.apps.find(a => a.id === entry.appId)
	if (!app) throw new Error("no app")
	return mount(ActionDoc, { props: { entry, app } })
}

function rowOf(entry: CatalogEntry) {
	return mount(CatalogRow, { props: { row: { kind: "entry", key: entry.key, entry, appId: entry.appId, pinned: false } } })
}

function defOf(type: string) {
	const d = [...shuffleDefs(), runsDef()].find(x => x.type === type)
	if (!d) throw new Error(`no def ${type}`)
	return d
}

function stub(bindings: Record<string, unknown>, wfOver: WfOver = WITH_KEYS, type = "shuffle_workflow_change") {
	const selected = ref({ id: "s1", data: { def: defOf(type), bindings, params: {}, result: null, name: "", foreach: null } })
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
		cat: catOf(wfOver),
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

interface Found {
	exists: () => boolean
	text: () => string
	find: (s: string) => Found
	findAll: (s: string) => Found[]
}

function expectKeys(el: Found, keys: string[] = [KEY_A, HOSTILE, KEY_B]) {
	expect(el.exists()).toBe(true)
	const rows = el.findAll("[data-test='shuffle-dest-key']")
	expect(rows.map(r => r.text())).toEqual(keys.map(destKeyRoute))
	for (const r of rows) expect(r.find("bdi").exists()).toBe(true)
	expect(el.find("img").exists()).toBe(false)
	expect(el.text()).toContain("<img src=x")
	expect(el.find("[data-test='shuffle-dest-whole']").text()).toBe(WHOLE_ARGUMENT_TEXT)
}

describe("a workflow listing's routes in the catalogue (SBD-4)", () => {
	it("keeps each key (non-strings and blanks dropped) and the whole-argument flag", () => {
		const sh = entryOf().meta.shuffle
		expect(sh?.destKeys).toEqual([KEY_A, HOSTILE, KEY_B])
		expect(sh?.wholeArgumentToDestination).toBe(true)
		const plain = entryOf({}).meta.shuffle
		expect(plain?.destKeys).toEqual([])
		expect(plain?.wholeArgumentToDestination).toBe(false)
	})

	it("badges 'Risk not checked' only for a workflow whose risk is a guess", () => {
		const unchecked = entryBadges(entryOf()).filter(b => b.key === "risk-unchecked")
		expect(unchecked).toEqual([{ key: "risk-unchecked", icon: "carbon:warning-alt", word: RISK_UNCHECKED_TAG, tone: "warning" }])
		expect(entryBadges(entryOf({})).some(b => b.key === "risk-unchecked")).toBe(false)
		expect(entryBadges(entryOf({ risk_unchecked: false })).some(b => b.key === "risk-unchecked")).toBe(false)
	})
})

describe("a workflow listing's routes where a workflow is chosen or read (SBD-4)", () => {
	it("the Configure workflow picker's row shows them as text, inside the button", async () => {
		const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: stub({ workflow_id: "", execution_argument: "" }) } }, attachTo: document.body })
		await flushPromises()
		const row = w.find("[data-wf='wf-2']")
		expect(row.exists()).toBe(true)
		const keys = row.find("[data-test='shuffle-dest-keys']")
		expectKeys(keys)
		expect(keys.text()).toContain(DEST_KEYS_LABEL)
		// the keys are the source, never read as where CoPilot's data goes (the approval card's route heading)
		expect(keys.text()).not.toContain(ROUTES_LABEL)
		// spans only: a <button> holds no list
		expect(keys.findAll("ul, li, p, div")).toHaveLength(0)
		expect(row.find("[data-test='shuffle-risk-unchecked']").text()).toContain(RISK_UNCHECKED_TAG)
		expect(w.find("[data-wf='wf-1'] [data-test='shuffle-dest-keys']").exists()).toBe(false)
		w.unmount()
	})

	it("the chosen workflow's card in Configure shows them", async () => {
		const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: stub({ workflow_id: "wf-2", execution_argument: "" }) } }, attachTo: document.body })
		await flushPromises()
		expectKeys(w.find("[data-test='shuffle-dest-keys']"))
		w.unmount()
	})

	it("the Apps & Actions row shows them and the 'Risk not checked' badge", () => {
		const w = rowOf(entryOf())
		expectKeys(w.find("[data-test='shuffle-dest-keys']"))
		expect(w.text()).toContain(RISK_UNCHECKED_TAG)
	})

	it("the documentation has its own titled section and the badge", () => {
		const w = docOf(entryOf())
		const section = w.find("[data-test='doc-dest-keys']")
		const h3 = section.find("h3")
		expect(h3.text()).toBe(DEST_KEYS_LABEL)
		expect(section.attributes("aria-labelledby")).toBe(h3.attributes("id"))
		const keys = section.find("[data-test='shuffle-dest-keys']")
		expectKeys(keys)
		// headless: the section's h3 titles it once
		expect(keys.text()).not.toContain(DEST_KEYS_LABEL)
		expect(w.text()).toContain(RISK_UNCHECKED_TAG)
	})

	it("the documentation says what 'Risk not checked' means and what to do, only when it applies", () => {
		const note = docOf(entryOf()).find("[data-test='doc-risk-unchecked']")
		expect(note.text()).toBe(`${RISK_UNCHECKED_TAG}: ${RISK_UNCHECKED_RUN_HINT}`)
		expect(docOf(entryOf({}), {}).find("[data-test='doc-risk-unchecked']").exists()).toBe(false)
		expect(docOf(entryOf({ risk_unchecked: false }), { risk_unchecked: false }).find("[data-test='doc-risk-unchecked']").exists()).toBe(false)
	})

	it("says the listing names at most 50 keys when it carries that many", () => {
		const many = Array.from({ length: MAX_FLOW_ROUTES }, (_, i) => `k${i}`)
		const w = rowOf(entryOf({ dest_keys: many }))
		expect(w.findAll("[data-test='shuffle-dest-key']")).toHaveLength(MAX_FLOW_ROUTES)
		expect(w.find("[data-test='shuffle-dest-cap']").text()).toBe(DEST_KEYS_CAP_TEXT)
		expect(rowOf(entryOf({ dest_keys: ["ip"] })).find("[data-test='shuffle-dest-cap']").exists()).toBe(false)
	})

	it("shows only the whole-argument line when no key is named", () => {
		const w = rowOf(entryOf({ whole_argument_to_destination: true }))
		expect(w.findAll("[data-test='shuffle-dest-key']")).toHaveLength(0)
		// no key is listed, so the line never points at "the keys listed"
		expect(w.find("[data-test='shuffle-dest-whole']").text()).toBe(WHOLE_ARGUMENT_NO_KEYS_TEXT)
		expect(w.find("[data-test='shuffle-dest-whole']").text()).not.toContain("keys listed")
	})

	it("a 'Recent runs' block's picker leaves them out: listing runs sends no argument", async () => {
		const w = mount(BlockConfig, {
			global: { provide: { [BuilderKey]: stub({ workflow_id: "", limit: "" }, WITH_KEYS, RUNS_TYPE) } },
			attachTo: document.body
		})
		await flushPromises()
		expect(w.find("[data-wf='wf-2']").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-dest-keys']").exists()).toBe(false)
		expect(w.text()).not.toContain(WHOLE_ARGUMENT_TEXT)
		w.unmount()
	})

	it("an older backend's answer (no fields) shows nothing new anywhere", async () => {
		const entry = entryOf({})
		expect(rowOf(entry).find("[data-test='shuffle-dest-keys']").exists()).toBe(false)
		expect(docOf(entry, {}).find("[data-test='doc-dest-keys']").exists()).toBe(false)
		const w = mount(BlockConfig, {
			global: { provide: { [BuilderKey]: stub({ workflow_id: "", execution_argument: "" }, {}) } },
			attachTo: document.body
		})
		await flushPromises()
		expect(w.find("[data-test='shuffle-dest-keys']").exists()).toBe(false)
		w.unmount()
	})
})
