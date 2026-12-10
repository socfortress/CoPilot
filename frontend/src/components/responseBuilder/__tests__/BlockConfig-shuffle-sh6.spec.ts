/**
 * SH6: a Shuffle starter template's blocks in Configure. A block naming its app by name (`name:<App>`, resolved per
 * customer by the backend) reads as that app, matched at launch, never the raw ref; once the customer's catalogue is
 * read, an app of that exact name shows its version, credentials (empty allowed: the backend picks a single saved
 * one) and argument fields, and a name it lacks says SH5's `shuffle_app_missing` text. The binding is never
 * rewritten. A workflow block with no workflow prompts for one of the customer's workflows (steps and risk), writing
 * its real id; a workflow the block type can't hold is shown disabled with the reason.
 */
import type { ShuffleData, ShuffleSourceState } from "../catalog"
import { flushPromises, mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog, NO_SHUFFLE_CUSTOMER } from "../catalog"
import { catalogueAnswer, CUSTOMER, shuffleData, shuffleDefs, shuffleSources, statusAnswer, workflowsAnswer, workflowsWithSteps } from "./fixtures/shuffle"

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
	const d = shuffleDefs().find(x => x.type === type)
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

const MATCHED = "TheHive 5 (matched in the customer's Shuffle at launch)"

describe("blockConfig: a name:<App> Shuffle action (SH6)", () => {
	it("reads the app matched by name, with its version, credentials, autopick help and argument fields", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:TheHive 5", action: "create_case", credential_id: "", arguments: "" })
		const { ctx, selected } = stub(node, catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-name-ref']").text()).toBe(MATCHED)
		expect(w.find(".rb-action-name").text()).toBe("Create case")
		expect(w.text()).toContain("TheHive 5 1.2.0 · Cases")
		const cred = w.find("[data-test='shuffle-credential']")
		expect(cred.exists()).toBe(true)
		const options = cred.findComponent(NSelect).props("options") as { label: string; value: string }[]
		expect(options).toEqual([{ label: "TheHive prod", value: "cred-1" }])
		expect(w.find("[data-test='shuffle-credential-autopick']").text()).toBe(
			"Left empty, the launch uses TheHive prod, TheHive 5's only saved credential."
		)
		const names = w.findAll(".rb-param-name").map(n => n.text())
		expect(names).toEqual(expect.arrayContaining(["title", "severity", "tlp"]))
		expect(w.find("[data-test='shuffle-credential-raw']").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-unavailable']").exists()).toBe(false)
		// never shown raw, never rewritten to the real id
		expect(w.text()).not.toContain("name:")
		expect(selected.value.data.bindings.app_id).toBe("name:TheHive 5")
		w.unmount()
	})

	it("picking a credential hides the autopick help; the binding still names the app", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:TheHive 5", action: "create_case", credential_id: "", arguments: "" })
		const { ctx, selected } = stub(node, catOf())
		const w = render(ctx)
		await flushPromises()
		w.find("[data-test='shuffle-credential']").findComponent(NSelect).vm.$emit("update:value", "cred-1")
		await flushPromises()
		expect(selected.value.data.bindings.credential_id).toBe("cred-1")
		expect(w.find("[data-test='shuffle-credential-autopick']").exists()).toBe(false)
		expect(selected.value.data.bindings.app_id).toBe("name:TheHive 5")
		w.unmount()
	})

	it("an app this customer's Shuffle lacks says the shuffle_app_missing text", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:IRIS_v2", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-name-ref']").text()).toBe("IRIS_v2 (matched in the customer's Shuffle at launch)")
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe("This customer's Shuffle has no IRIS_v2 app")
		expect(w.find("[data-test='shuffle-credential']").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-credential-raw']").text()).toContain(
			"Saved credentials can't be picked until this customer's Shuffle has the IRIS_v2 app."
		)
		expect(w.find("[data-test='shuffle-credential-raw']").text()).not.toContain("the launch uses")
		expect(w.find("[data-test='shuffle-stored']").text()).toBe("runs: IRIS_v2 › create_case")
		expect(w.text()).not.toContain("name:")
		w.unmount()
	})

	it("an app of that name without the action keeps the not-in-catalogue text", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:TheHive 5", action: "no_such", credential_id: "", arguments: "" })
		const { ctx } = stub(node, catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe("no_such isn't in acme's Shuffle catalogue")
		expect(w.find("[data-test='shuffle-credential-raw']").text()).toContain(
			"The action isn't in the customer's Shuffle catalogue, so its saved credentials can't be listed."
		)
		expect(w.find("[data-test='shuffle-credential-raw']").text()).not.toContain("once TheHive 5 is matched")
		w.unmount()
	})

	it("before the catalogue is read: only the matched-at-launch text, never missing", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:IRIS_v2", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, catOf({}, { sources: false }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-name-ref']").text()).toBe("IRIS_v2 (matched in the customer's Shuffle at launch)")
		expect(w.text()).not.toContain("has no IRIS_v2")
		expect(w.find("[data-test='shuffle-unavailable']").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-credential-raw']").text()).toContain(
			"Saved credentials are listed once IRIS_v2 is matched in this customer's Shuffle; left empty, the launch uses its only saved credential."
		)
		w.unmount()
	})

	it("while the customer's Shuffle is idle it says so, never missing", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:IRIS_v2", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, catOf({ data: null, requested: false }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-name-ref']").exists()).toBe(true)
		expect(w.text()).not.toContain("has no IRIS_v2")
		w.unmount()
	})

	it("no autopick help when the app has two saved credentials: the credential issue speaks alone", async () => {
		const catalogue = catalogueAnswer()
		catalogue.apps[0] = {
			...catalogue.apps[0],
			credentials: [
				{ id: "cred-1", label: "TheHive prod" },
				{ id: "cred-2", label: "TheHive lab" }
			]
		}
		const node = shuffleNode("shuffle_action_write", { app_id: "name:TheHive 5", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, catOf(withData({ catalogue })))
		const w = render(ctx)
		await flushPromises()
		const cred = w.find("[data-test='shuffle-credential']")
		expect(cred.find(".rb-field-err").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-credential-autopick']").exists()).toBe(false)
		w.unmount()
	})

	it("no autopick help when the app has no saved credential", async () => {
		const catalogue = catalogueAnswer()
		catalogue.apps[0] = { ...catalogue.apps[0], credentials: [] }
		const node = shuffleNode("shuffle_action_write", { app_id: "name:TheHive 5", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, catOf(withData({ catalogue })))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-credential']").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-credential-autopick']").exists()).toBe(false)
		w.unmount()
	})

	it("editing a field of the matched app's schema writes the arguments and keeps the name ref", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:TheHive 5", action: "create_case", credential_id: "", arguments: "" })
		const { ctx, selected } = stub(node, catOf())
		const w = render(ctx)
		await flushPromises()
		const tlp = w.findAll(".rb-param").find(p => p.find(".rb-param-name").text() === "tlp")
		expect(tlp).toBeDefined()
		tlp?.findComponent(NSelect).vm.$emit("update:value", "AMBER")
		await flushPromises()
		const args = selected.value.data.bindings.arguments
		expect(typeof args).toBe("string")
		expect(JSON.parse(String(args))).toMatchObject({ tlp: "AMBER" })
		expect(selected.value.data.bindings.app_id).toBe("name:TheHive 5")
		w.unmount()
	})

	it("a real app id reads as before (no matched-at-launch line)", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-name-ref']").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-credential-autopick']").exists()).toBe(false)
		expect(w.find(".rb-action-name").text()).toBe("Create case")
		w.unmount()
	})
})

describe("blockConfig: a Shuffle workflow block with no workflow (SH6)", () => {
	it("prompts for one of the customer's workflows with their steps and risk, and writes the real id", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "", execution_argument: "{\"ip\":\"1.2.3.4\"}" })
		const { ctx, selected, setLiteral } = stub(node, catOf(withData({ workflows: workflowsWithSteps() })))
		const w = render(ctx)
		await flushPromises()
		const pick = w.find("[data-test='shuffle-workflow-pick']")
		expect(pick.exists()).toBe(true)
		expect(pick.find(".rb-wf-label").text()).toBe("Pick one of this customer's workflows")
		// RB-33: the visible question names the list of choices it heads
		const labelId = pick.find(".rb-wf-label").attributes("id")
		expect(labelId).toBeTruthy()
		expect(pick.find("ul.rb-wf-list").attributes("aria-labelledby")).toBe(labelId)
		expect(pick.find("ul.rb-wf-list").attributes("aria-label")).toBeUndefined()
		const rows = pick.findAll(".rb-wf-row")
		expect(rows.map(r => r.find(".rb-wf-name").text()).sort()).toEqual(["Block on firewall", "Enrich IP"])
		const enrich = pick.find("[data-wf='wf-1']")
		expect(enrich.text()).toContain("3 steps · 1 change (needs approval) · 1 write")
		expect(enrich.find(".rb-wf-risk").text()).toBe("Changes (needs approval)")
		expect(pick.find("[data-wf='wf-2']").text()).toContain("2 steps")
		expect(enrich.attributes("disabled")).toBeUndefined()
		await enrich.trigger("click")
		expect(setLiteral).toHaveBeenCalledWith(selected.value, "workflow_id", "wf-1")
		await flushPromises()
		expect(w.find("[data-test='shuffle-workflow-pick']").exists()).toBe(false)
		expect(selected.value.data.bindings.execution_argument).toBe("{\"ip\":\"1.2.3.4\"}")
		w.unmount()
	})

	it("on a read block a workflow that changes data is disabled with the reason, and writes nothing", async () => {
		const node = shuffleNode("shuffle_workflow_read", { workflow_id: "", execution_argument: "" })
		const { ctx, setLiteral } = stub(node, catOf(withData({ workflows: workflowsAnswer() })))
		const w = render(ctx)
		await flushPromises()
		const change = w.find("[data-wf='wf-2']")
		expect(change.attributes("disabled")).toBeDefined()
		expect(change.find(".rb-wf-refusal").text()).toBe("That one needs a Shuffle block that needs approval: add it from Apps & Actions instead.")
		await change.trigger("click")
		expect(setLiteral).not.toHaveBeenCalled()
		const read = w.find("[data-wf='wf-1']")
		expect(read.attributes("disabled")).toBeUndefined()
		expect(read.find(".rb-wf-risk").text()).toBe("Read")
		expect(read.find(".rb-wf-refusal").exists()).toBe(false)
		w.unmount()
	})

	it("a customer whose Shuffle lists no workflows is told so", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "", execution_argument: "" })
		const { ctx } = stub(node, catOf(withData({ workflows: { success: true, message: "ok", workflows: [] } })))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-workflow-pick']").text()).toContain("This customer's Shuffle lists no workflows.")
		w.unmount()
	})

	it("a failed workflows read says so, with a retry, never 'lists no workflows'", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "", execution_argument: "" })
		const cat = catOf(withData({ workflows: null, workflowsError: "timeout" }))
		const { ctx } = stub(node, cat)
		const w = render(ctx)
		await flushPromises()
		const pick = w.find("[data-test='shuffle-workflow-pick']")
		expect(pick.text()).not.toContain("lists no workflows")
		expect(pick.find("[data-test='shuffle-workflows-unread']").text()).toBe("The workflows couldn't be read: timeout")
		cat.load.mockClear()
		await pick.find("[data-test='shuffle-workflows-retry']").trigger("click")
		expect(cat.load).toHaveBeenCalledWith("shuffle", true)
		w.unmount()
	})

	it("a customer whose Shuffle is unavailable is given the reason, never 'lists no workflows'", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "", execution_argument: "" })
		const { ctx } = stub(node, catOf(withData({ status: statusAnswer(false, "no org mapped"), catalogue: null, workflows: null })))
		const w = render(ctx)
		await flushPromises()
		const pick = w.find("[data-test='shuffle-workflow-pick']")
		expect(pick.text()).not.toContain("lists no workflows")
		expect(pick.find("[data-test='shuffle-workflows-unread']").text()).toBe("Not available: no org mapped")
		w.unmount()
	})

	it("with no customer it asks for one, never 'lists no workflows'", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "", execution_argument: "" })
		const { ctx } = stub(node, catOf({ customer: null, data: null }, { customer: null }))
		const w = render(ctx)
		await flushPromises()
		const pick = w.find("[data-test='shuffle-workflow-pick']")
		expect(pick.text()).not.toContain("lists no workflows")
		expect(pick.find("[data-test='shuffle-workflows-unread']").text()).toBe(NO_SHUFFLE_CUSTOMER)
		expect(pick.find("[data-test='shuffle-workflows-retry']").exists()).toBe(false)
		w.unmount()
	})

	it("a bound workflow shows no prompt", async () => {
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "wf-2", execution_argument: "" })
		const { ctx } = stub(node, catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-workflow-pick']").exists()).toBe(false)
		expect(w.find(".rb-action-name").text()).toBe("Block on firewall")
		w.unmount()
	})

	it("a workflow named by name reads that workflow, matched at launch", async () => {
		const node = shuffleNode("shuffle_workflow_read", { workflow_id: "name:Enrich IP", execution_argument: "" })
		const { ctx, selected } = stub(node, catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-workflow-pick']").exists()).toBe(false)
		expect(w.find(".rb-action-name").text()).toBe("Enrich IP")
		expect(w.find("[data-test='shuffle-name-ref']").text()).toBe("Enrich IP (matched in the customer's Shuffle at launch)")
		expect(selected.value.data.bindings.workflow_id).toBe("name:Enrich IP")
		w.unmount()
	})

	it("workflow names are shown as text", async () => {
		const wf = workflowsAnswer()
		wf.workflows[0] = { ...wf.workflows[0], name: "<img src=x onerror=alert(1)>" }
		const node = shuffleNode("shuffle_workflow_change", { workflow_id: "", execution_argument: "" })
		const { ctx } = stub(node, catOf(withData({ workflows: wf })))
		const w = render(ctx)
		await flushPromises()
		const pick = w.find("[data-test='shuffle-workflow-pick']")
		expect(pick.find("img").exists()).toBe(false)
		expect(pick.text()).toContain("<img src=x onerror=alert(1)>")
		w.unmount()
	})
})
