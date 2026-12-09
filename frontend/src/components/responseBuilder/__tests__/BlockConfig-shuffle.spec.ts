/**
 * SH2: a Shuffle block's Configure pane. A known action renders one control per schema property (text, enum
 * select, the bool control, a number, JSON text), required ones marked, and writes them as one typed JSON literal;
 * the app's saved credentials are a picker with its issue; an action the catalogue doesn't know falls back to the
 * raw `arguments` editor; a workflow block shows its facts and a bindable execution argument.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { NInputNumber, NSelect } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import BoolParamField from "../BoolParamField.vue"
import { applyPreset, buildCatalog } from "../catalog"
import { NOT_AN_INPUT } from "../shuffle"
import { CUSTOMER, READ_KEY, shuffleData, shuffleDefs, shuffleSources, WF_READ_KEY, WRITE_KEY } from "./fixtures/shuffle"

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

const MODEL = buildCatalog(shuffleSources())

function defOf(type: string) {
	const d = shuffleDefs().find(x => x.type === type)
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
		cat: { model: ref(MODEL), shuffleCustomer: ref(CUSTOMER), load },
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

function paramRow(w: ReturnType<typeof render>, name: string) {
	const row = w.findAll(".rb-param").find(r => r.find(".rb-param-name").text() === name)
	if (!row) throw new Error(`no parameter row ${name}`)
	return row
}

function boundInputs(w: ReturnType<typeof render>): string[] {
	return w.findAll(".bf-stub").map(b => b.attributes("data-input") || "")
}

function argsOf(node: ReturnType<typeof shuffleNode>): Record<string, unknown> {
	const raw = node.data.bindings.arguments
	return typeof raw === "string" && raw ? (JSON.parse(raw) as Record<string, unknown>) : {}
}

describe("blockConfig: a Shuffle action", () => {
	it("reads the customer's Shuffle when a Shuffle block is selected", () => {
		const { ctx, load } = stub(shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "" }))
		render(ctx).unmount()
		expect(load).toHaveBeenCalledWith("shuffle")
	})

	it("renders one control per schema property, required ones marked, and the action's facts", async () => {
		const { ctx } = stub(shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "{\"severity\":2}" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-action-name").text()).toBe("Create case")
		expect(w.text()).toContain("TheHive 5 1.2.0 · Cases")
		expect(w.text()).toContain("Writes · Sends data to TheHive 5 via Shuffle")
		expect(w.find(".rb-params-label").text()).toBe("Arguments")
		expect(paramRow(w, "title").find(".rb-bf-req").text()).toBe("Required")
		expect(paramRow(w, "severity").find(".rb-bf-req").text()).toBe("Optional")
		expect(paramRow(w, "title").find("textarea").exists()).toBe(true)
		expect(paramRow(w, "severity").findComponent(NInputNumber).exists()).toBe(true)
		expect(paramRow(w, "ratio").findComponent(NInputNumber).exists()).toBe(true)
		expect(paramRow(w, "tlp").findComponent(NSelect).exists()).toBe(true)
		expect(paramRow(w, "flag").findComponent(BoolParamField).exists()).toBe(true)
		expect(paramRow(w, "tags").find("textarea").attributes("placeholder")).toBe("JSON")
		expect(paramRow(w, "custom").find("textarea").exists()).toBe(true)
		// the required title is said to be missing
		expect(paramRow(w, "title").find(".rb-param-err").text()).toBe("Required · not set")
		// the card and the fields own the app, the action, the credential and the arguments
		expect(boundInputs(w)).toEqual([])
		w.unmount()
	})

	it("writes what is typed as one typed JSON literal", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "{\"severity\":2}" })
		const { ctx, selected } = stub(node)
		const w = render(ctx)
		await flushPromises()
		await paramRow(w, "title").find("textarea").setValue("Phishing")
		expect(argsOf(selected.value)).toEqual({ severity: 2, title: "Phishing" })
		paramRow(w, "severity").findComponent(NInputNumber).vm.$emit("update:value", 4)
		await flushPromises()
		expect(argsOf(selected.value)).toEqual({ severity: 4, title: "Phishing" })
		await paramRow(w, "tags").find("textarea").setValue("[\"phish\"]")
		expect(argsOf(selected.value).tags).toEqual(["phish"])
		await paramRow(w, "custom").find("textarea").setValue("{oops")
		expect(argsOf(selected.value).custom).toBe("{oops")
		expect(paramRow(w, "custom").find(".rb-param-err").text()).toBe("Not valid JSON")
		expect(paramRow(w, "title").find(".rb-param-err").exists()).toBe(false)
		w.unmount()
	})

	it("offers the app's saved credentials and says when one must be picked", async () => {
		const data = shuffleData()
		const thehive = data.catalogue?.apps[0]
		if (!thehive) throw new Error("no app")
		thehive.credentials = [
			{ id: "cred-1", label: "TheHive prod" },
			{ id: "cred-2", label: "TheHive lab" }
		]
		const model = buildCatalog(shuffleSources({ data }))
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "" })
		const { ctx, selected } = stub(node, { cat: { model: ref(model), shuffleCustomer: ref(CUSTOMER), load: vi.fn() } })
		const w = render(ctx)
		await flushPromises()
		const field = w.find("[data-test=\"shuffle-credential\"]")
		expect(field.find("label").text()).toBe("Saved credential (TheHive 5)")
		expect(field.text()).toContain("Pick a saved credential for TheHive 5")
		expect(field.findComponent(NSelect).props("options")).toEqual([
			{ label: "TheHive prod", value: "cred-1" },
			{ label: "TheHive lab", value: "cred-2" }
		])
		field.findComponent(NSelect).vm.$emit("update:value", "cred-2")
		await flushPromises()
		expect(selected.value.data.bindings.credential_id).toBe("cred-2")
		expect(w.find("[data-test=\"shuffle-credential\"]").text()).not.toContain("Pick a saved credential for")
		w.unmount()
	})

	it("needs nothing picked when the app has one saved credential, and names one that isn't the app's", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "" })
		const { ctx, selected } = stub(node)
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test=\"shuffle-credential\"] .rb-field-err").exists()).toBe(false)
		selected.value.data.bindings.credential_id = "stale"
		await flushPromises()
		expect(w.find("[data-test=\"shuffle-credential\"] .rb-field-err").text()).toBe("This credential isn't one of TheHive 5's saved credentials")
		w.unmount()
	})

	it("binds one argument on its own to a run input or block output, and back to the field", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "{\"severity\":2,\"title\":\"Phish\"}" })
		const { ctx, selected } = stub(node)
		const w = render(ctx)
		await flushPromises()
		const bind = paramRow(w, "title").findAll("button").find(b => b.text().includes("Bind to a run input or block output"))
		await bind?.trigger("click")
		expect(selected.value.data.bindings["arg.title"]).toBe("Phish")
		expect(argsOf(selected.value)).toEqual({ severity: 2 })
		// its editor is a BindingField for `arg.title`, and a bound required argument isn't "not set"
		expect(paramRow(w, "title").find(".bf-stub").attributes("data-input")).toBe("arg.title")
		expect(paramRow(w, "title").find(".rb-param-err").exists()).toBe(false)
		selected.value.data.bindings["arg.title"] = { node: "fmt", path: "text" }
		await flushPromises()
		const back = paramRow(w, "title").findAll("button").find(b => b.text().includes("Type the value instead"))
		await back?.trigger("click")
		expect(Object.hasOwn(selected.value.data.bindings, "arg.title")).toBe(false)
		expect(paramRow(w, "title").find("textarea").exists()).toBe(true)
		expect(paramRow(w, "title").find(".rb-param-err").text()).toBe("Required · not set")
		w.unmount()
	})

	it("falls back to the raw arguments editor for an action the catalogue doesn't know", async () => {
		const { ctx, selected } = stub(shuffleNode("shuffle_action_read", { app_id: "app-thehive", action: "gone_action", credential_id: "", arguments: "{\"a\":1}" }))
		const w = render(ctx)
		await flushPromises()
		expect(boundInputs(w)).toEqual(["arguments"])
		expect(w.text()).toContain(`gone_action isn't in ${CUSTOMER}'s Shuffle catalogue`)
		expect(w.text()).toContain("Choose a Shuffle action")
		expect(w.find(".rb-params").exists()).toBe(false)
		// SH1 declares credential_id a select with no options: its id is typed instead, never an empty pick list
		const raw = w.find("[data-test=\"shuffle-credential-raw\"]")
		expect(raw.exists()).toBe(true)
		expect(raw.findComponent(NSelect).exists()).toBe(false)
		await raw.find("input").setValue("cred-9")
		expect(selected.value.data.bindings.credential_id).toBe("cred-9")
		w.unmount()
	})

	it("names the stored app and action when the catalogue can't show them", async () => {
		const model = buildCatalog(shuffleSources({ data: null, requested: false }))
		const { ctx } = stub(shuffleNode("shuffle_action_read", { app_id: "app-thehive", action: "get_case", credential_id: "", arguments: "" }), {
			cat: { model: ref(model), shuffleCustomer: ref(CUSTOMER), load: vi.fn() }
		})
		const w = render(ctx)
		await flushPromises()
		expect(w.text()).toContain(`Open to load ${CUSTOMER}'s Shuffle apps`)
		expect(w.find("[data-test=\"shuffle-stored\"]").text()).toBe("runs: app-thehive › get_case")
		w.unmount()
	})

	it("renders a read action placed from the catalogue with its schema's inputs", async () => {
		const entry = MODEL.byKey.get(READ_KEY)
		if (!entry) throw new Error("no read entry")
		const preset = applyPreset(entry)
		const node = shuffleNode(entry.nodeType, { ...preset.bindings }, { ...preset.params })
		expect(node.data.def.type).toBe("shuffle_action_read")
		const { ctx } = stub(node)
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-action-name").text()).toBe("Get case")
		expect(paramRow(w, "case_id").find(".rb-bf-req").text()).toBe("Required")
		expect(paramRow(w, "case_id").find("textarea").exists()).toBe(true)
		expect(paramRow(w, "case_id").find(".rb-param-err").text()).toBe("Required · not set")
		expect(w.text()).toContain("Read · Sends data to TheHive 5 via Shuffle")
		w.unmount()
	})

	it("lists values held for properties the action doesn't list, and removes them", async () => {
		const node = shuffleNode("shuffle_action_read", {
			app_id: "app-thehive",
			action: "get_case",
			credential_id: "",
			arguments: "{\"case_id\":\"42\",\"gone\":\"x\"}",
			"arg.old": "y"
		})
		const { ctx, selected } = stub(node)
		const w = render(ctx)
		await flushPromises()
		const extras = w.findAll("[data-test=\"shuffle-extra-arg\"]")
		expect(extras.map(x => x.find(".rb-param-name").text())).toEqual(["gone", "old"])
		expect(extras[0].text()).toContain(NOT_AN_INPUT)
		await extras[0].findAll("button").find(b => b.text().includes("Remove"))?.trigger("click")
		expect(argsOf(selected.value)).toEqual({ case_id: "42" })
		await w.findAll("[data-test=\"shuffle-extra-arg\"]")[0].findAll("button").find(b => b.text().includes("Remove"))?.trigger("click")
		expect(Object.hasOwn(selected.value.data.bindings, "arg.old")).toBe(false)
		expect(w.find("[data-test=\"shuffle-extra-arg\"]").exists()).toBe(false)
		w.unmount()
	})

	it("says the optional ones are arguments when it collapses them", async () => {
		const data = shuffleData()
		const thehive = data.catalogue?.apps[0]
		if (!thehive?.actions) throw new Error("no actions")
		const properties: Record<string, { type: string }> = { must: { type: "string" } }
		for (let i = 0; i < 9; i++) properties[`opt${i}`] = { type: "string" }
		thehive.actions[0].input_schema = { type: "object", properties, required: ["must"] }
		const model = buildCatalog(shuffleSources({ data }))
		const { ctx } = stub(shuffleNode("shuffle_action_read", { app_id: "app-thehive", action: "get_case", credential_id: "", arguments: "" }), {
			cat: { model: ref(model), shuffleCustomer: ref(CUSTOMER), load: vi.fn() }
		})
		const w = render(ctx)
		await flushPromises()
		expect(w.text()).toContain("Show optional arguments (9)")
		expect(w.text()).not.toContain("optional parameters")
		w.unmount()
	})

	it("keeps the arguments editor when arguments is bound to a block output", async () => {
		const { ctx } = stub(
			shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "cred-1", arguments: { node: "fmt", path: "text" } })
		)
		const w = render(ctx)
		await flushPromises()
		expect(boundInputs(w)).toEqual(["arguments"])
		expect(w.find(".rb-params").exists()).toBe(false)
		expect(w.text()).toContain("Bound as a whole")
		w.unmount()
	})

	it("refuses an action of another risk in Change action, and applies one of its own type", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "" })
		const { ctx, selected, setLiteral } = stub(node)
		const w = render(ctx)
		await flushPromises()
		const change = w.findAll("button").find(b => b.text().includes("Change action"))
		await change?.trigger("click")
		const picker = w.findComponent({ name: "AppsBrowser" })
		expect(picker.attributes("data-scope")).toBe("shuffle")
		picker.vm.$emit("pick", MODEL.byKey.get(READ_KEY))
		await flushPromises()
		expect(w.find(".rb-picker-refusal").text()).toBe("That one needs a read-only Shuffle block: add it from Apps & Actions instead.")
		expect(selected.value.data.bindings.action).toBe("create_case")
		picker.vm.$emit("pick", MODEL.byKey.get(WRITE_KEY))
		await flushPromises()
		expect(setLiteral).toHaveBeenCalledWith(selected.value, "action", "create_case")
		expect(selected.value.data.bindings.credential_id).toBe("cred-1")
		expect(argsOf(selected.value)).toEqual({ severity: 2 })
		w.unmount()
	})

	it("says why a workflow can't be set on an action block", async () => {
		const node = shuffleNode("shuffle_action_read", { app_id: "app-thehive", action: "get_case", credential_id: "", arguments: "" })
		const { ctx, selected } = stub(node)
		const w = render(ctx)
		await flushPromises()
		await w.findAll("button").find(b => b.text().includes("Change action"))?.trigger("click")
		w.findComponent({ name: "AppsBrowser" }).vm.$emit("pick", MODEL.byKey.get(WF_READ_KEY))
		await flushPromises()
		expect(w.find(".rb-picker-refusal").text()).toBe("That's a Shuffle workflow: add it with the Shuffle workflow tile instead.")
		expect(selected.value.data.bindings.action).toBe("get_case")
		w.unmount()
	})

	it("asks before switching a reopened block whose arguments are only in its literal", async () => {
		// a saved playbook reopened: the arguments literal holds the values, params is empty
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "create_case", credential_id: "", arguments: "{\"title\":\"Phish\"}" })
		const { ctx, selected, setLiteral } = stub(node)
		const w = render(ctx)
		await flushPromises()
		await w.findAll("button").find(b => b.text().includes("Change action"))?.trigger("click")
		const other = MODEL.byKey.get(WRITE_KEY)
		w.findComponent({ name: "AppsBrowser" }).vm.$emit("pick", other)
		await flushPromises()
		expect(w.find(".rb-picker-confirm").text()).toContain("clears the parameters you set")
		expect(setLiteral).not.toHaveBeenCalled()
		expect(argsOf(selected.value)).toEqual({ title: "Phish" })
		w.unmount()
	})
})

describe("blockConfig: a Shuffle workflow", () => {
	it("shows the workflow's facts and a bindable execution argument", async () => {
		const { ctx } = stub(shuffleNode("shuffle_workflow_read", { workflow_id: "wf-1", execution_argument: "not json" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-action-name").text()).toBe("Enrich IP")
		expect(w.text()).toContain("3 steps · apps: OpenCTI, TheHive 5 · triggers: webhook")
		expect(boundInputs(w)).toEqual(["execution_argument"])
		expect(w.text()).toContain("Sent to the workflow as its execution argument: a JSON object, or empty to send none.")
		expect(w.text()).toContain("Not a JSON object: the run refuses it.")
		w.unmount()
	})

	it("asks to choose a workflow when none is set", async () => {
		const { ctx } = stub(shuffleNode("shuffle_workflow_read", { workflow_id: "", execution_argument: "" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.text()).toContain("Choose a workflow")
		expect(w.text()).not.toContain("Not a JSON object")
		w.unmount()
	})
})
