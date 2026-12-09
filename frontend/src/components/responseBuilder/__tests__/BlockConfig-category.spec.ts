/**
 * SH10: an "any tool" block (`category:EDR` + `label:Isolate host`, SH7b) in Configure. The card names it "Any EDR ·
 * Isolate host" and says what it resolves to for the run's customer now; its value is a binding of its own ("Value",
 * `arg._value`); the credential is left to the launch (the resolved app's only one) unless the app has several; a
 * label the customer's catalogue doesn't list is said per what is missing, never as a vendor's catalogue; a block
 * whose label now needs a stronger type says so; and Change action picks among the category's labels, keeping the
 * value. The bindings are never rewritten to a vendor's ids.
 */
import type { CatalogEntry, ShuffleSourceState } from "../catalog"
import type { ShuffleCatalogueResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { catalogueWithCategories, categoriesAnswer, categorySources, crowdStrikeApp, CUSTOMER, ISOLATE_KEY, SEARCH_HOSTS_KEY, shuffleDefs } from "./fixtures/shuffle"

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
		setup: props => () =>
			h("div", { class: "bf-stub", "data-input": (props.input as { name: string }).name, "data-optional-allowed": String((props.input as { optional_allowed?: boolean }).optional_allowed) }, [
				h("span", { class: "bf-label" }, String((props.input as { label?: string }).label ?? "")),
				h("span", { class: "bf-help" }, String((props.input as { help?: string }).help ?? ""))
			])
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

const ISOLATE = { app_id: "category:EDR", action: "label:Isolate host", credential_id: "", arguments: "{}" }

function anyNode(type: string, bindings: Record<string, unknown>) {
	return { id: "s1", data: { def: defOf(type), bindings, params: {}, result: null, name: "", foreach: null } }
}

function catOf(over: Partial<ShuffleCatalogueResponse> = {}, state: Partial<ShuffleSourceState> = {}) {
	const sources = categorySources(over, state)
	return {
		model: ref(buildCatalog(sources)),
		sources: ref(sources),
		shuffleCustomer: ref<string | null>(CUSTOMER),
		load: vi.fn()
	}
}

function stub(node: ReturnType<typeof anyNode>, cat: ReturnType<typeof catOf>) {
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

function entryOf(cat: ReturnType<typeof catOf>, key: string): CatalogEntry {
	const e = cat.model.value.byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}

describe("blockConfig: an any-tool block (SH10)", () => {
	it("names it Any EDR · Isolate host and says what it resolves to for the customer now", async () => {
		const { ctx, selected } = stub(anyNode("shuffle_action_change", { ...ISOLATE }), catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-action-name").text()).toBe("Any EDR · Isolate host")
		expect(w.find(".rb-action-ident").text()).toBe("label:Isolate host")
		expect(w.text()).toContain("Resolves now to CrowdStrike › contain_host")
		expect(w.find("[data-test='shuffle-name-ref']").text()).toBe(
			"Matched to this customer's chosen tool and its action with this label when validated and launched"
		)
		expect(w.find("[data-test='any-tool-type-hold']").exists()).toBe(false)
		// never rewritten to the vendor's ids
		expect(selected.value.data.bindings).toEqual(ISOLATE)
		w.unmount()
	})

	it("offers the value as a binding of its own, never as a typed argument or a refused input", async () => {
		const { ctx } = stub(anyNode("shuffle_action_change", { ...ISOLATE, "arg._value": { entity: "host" } }), catOf())
		const w = render(ctx)
		await flushPromises()
		const value = w.find("[data-test='any-tool-value'] .bf-stub")
		expect(value.attributes("data-input")).toBe("arg._value")
		expect(value.find(".bf-label").text()).toBe("Value")
		expect(value.find(".bf-help").text()).toContain("CoPilot gives it to the one input of this customer's tool that takes it")
		expect(w.text()).not.toContain("Type the value instead")
		expect(w.find("[data-test='shuffle-extra-arg']").exists()).toBe(false)
		expect(w.text()).not.toContain("Not one of this action's inputs")
		w.unmount()
	})

	it("cF-8: its arguments may be optional block-output bindings on a read block, never on a change block", async () => {
		const read = stub(anyNode("shuffle_action_read", { ...ISOLATE, action: "label:Search Hosts", "arg._value": { node: "a", path: "text", optional: true } }), catOf())
		const r = render(read.ctx)
		await flushPromises()
		expect(r.find("[data-test='any-tool-value'] .bf-stub").attributes("data-optional-allowed")).toBe("true")
		r.unmount()
		const change = stub(anyNode("shuffle_action_change", { ...ISOLATE, "arg._value": { entity: "host" } }), catOf())
		const c = render(change.ctx)
		await flushPromises()
		expect(c.find("[data-test='any-tool-value'] .bf-stub").attributes("data-optional-allowed")).toBe("false")
		c.unmount()
	})

	it("is offered the value field before one is bound; another argument is sent by its name", async () => {
		const { ctx } = stub(anyNode("shuffle_action_change", { ...ISOLATE, "arg.duration": "60" }), catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='any-tool-value'] .bf-stub").attributes("data-input")).toBe("arg._value")
		const extra = w.find("[data-test='shuffle-extra-arg']")
		expect(extra.text()).toContain("duration")
		expect(extra.find("[data-test='any-tool-extra-arg']").text()).toBe("Sent to the chosen tool's action by this input name")
		expect(extra.text()).not.toContain("Not one of this action's inputs")
		w.unmount()
	})

	it("one saved credential: left to the launch, no picker", async () => {
		const { ctx } = stub(anyNode("shuffle_action_change", { ...ISOLATE }), catOf())
		const w = render(ctx)
		await flushPromises()
		const cred = w.find("[data-test='shuffle-credential']")
		expect(cred.find("label").text()).toBe("Saved credential (CrowdStrike)")
		expect(cred.findComponent(NSelect).exists()).toBe(false)
		expect(w.find("[data-test='shuffle-credential-autopick']").text()).toBe("Left empty, the launch uses CS prod, CrowdStrike's only saved credential.")
		expect(w.find("[data-test='shuffle-credential-raw']").exists()).toBe(false)
		w.unmount()
	})

	it("two saved credentials: the picker, saying a pick ties the block to the tool", async () => {
		const cs = crowdStrikeApp()
		cs.credentials = [
			{ id: "cred-cs", label: "CS prod" },
			{ id: "cred-cs2", label: "CS lab" }
		]
		const c = catalogueWithCategories()
		const cat = catOf({ apps: [...c.apps.filter(a => a.app_id !== "app-cs"), cs] })
		const { ctx, selected } = stub(anyNode("shuffle_action_change", { ...ISOLATE }), cat)
		const w = render(ctx)
		await flushPromises()
		const cred = w.find("[data-test='shuffle-credential']")
		const select = cred.findComponent(NSelect)
		expect(select.exists()).toBe(true)
		expect(select.props("options")).toEqual([
			{ label: "CS prod", value: "cred-cs" },
			{ label: "CS lab", value: "cred-cs2" }
		])
		expect(w.find("[data-test='any-tool-credential-ties']").text()).toBe("Picking one ties this block to CrowdStrike")
		expect(w.find("[data-test='shuffle-credential-autopick']").exists()).toBe(false)
		select.vm.$emit("update:value", "cred-cs2")
		await flushPromises()
		expect(selected.value.data.bindings.credential_id).toBe("cred-cs2")
		w.unmount()
	})

	it("a label the customer's catalogue doesn't list is said as such, never as a vendor's catalogue", async () => {
		const { ctx } = stub(anyNode("shuffle_action_change", { ...ISOLATE, action: "label:Quarantine file" }), catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe("Quarantine file isn't a label listed for acme's EDR tool; Validate checks it")
		expect(w.text()).not.toContain("Shuffle catalogue")
		expect(w.find("[data-test='shuffle-stored']").text()).toBe("runs: Any EDR · Quarantine file")
		expect(w.find("[data-test='shuffle-credential-raw']").text()).toContain("Saved credentials are listed once this customer's chosen tool is known here")
		w.unmount()
	})

	it("an unknown category, a missing label and unreadable choices each say what is missing", async () => {
		const unknown = stub(anyNode("shuffle_action_change", { ...ISOLATE, app_id: "category:bogus" }), catOf())
		let w = render(unknown.ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe("CoPilot doesn't know this tool category; Validate refuses it")
		w.unmount()
		const nolabel = stub(anyNode("shuffle_action_change", { ...ISOLATE, action: "" }), catOf())
		w = render(nolabel.ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe("Choose a label")
		w.unmount()
		const unread = stub(anyNode("shuffle_action_change", { ...ISOLATE }), catOf({ categories: [], categories_unavailable: true }))
		w = render(unread.ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe("This customer's tool choices couldn't be read from Shuffle; Validate checks it")
		w.unmount()
	})

	it("a label that now resolves to a change on a read block says to add it again", async () => {
		const { ctx } = stub(anyNode("shuffle_action_read", { ...ISOLATE }), catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='any-tool-type-hold']").text()).toBe(
			"CrowdStrike's action for this label needs a Shuffle block that needs approval: delete this block and add Any EDR · Isolate host again from Apps & Actions."
		)
		w.unmount()
	})

	it("an unresolved label: its resolution, and no type warning (it was placed as a change)", async () => {
		const { ctx } = stub(anyNode("shuffle_action_change", { app_id: "category:Network", action: "label:Block IP", credential_id: "", arguments: "{}" }), catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-action-name").text()).toBe("Any Network · Block IP")
		expect(w.text()).toContain("No tool chosen in Shuffle for Network")
		expect(w.find("[data-test='any-tool-type-hold']").exists()).toBe(false)
		w.unmount()
	})

	it("change action picks among the category's labels, keeps the value and drops other arguments", async () => {
		const cat = catOf()
		const { ctx, selected, setLiteral } = stub(
			anyNode("shuffle_action_read", { ...ISOLATE, action: "label:Search Hosts", "arg._value": { entity: "host" }, "arg.limit": "5", category_ref: "edr/search hosts" }),
			cat
		)
		const w = render(ctx)
		await flushPromises()
		await w.findAll(".rb-link-btn").find(b => b.text() === "Change action")?.trigger("click")
		await flushPromises()
		const browser = w.findComponent({ name: "AppsBrowser" })
		expect(browser.props("scopeAppId")).toBe("shuffle_any:edr")
		// a vendor's action is refused on an any-tool block
		const vendor = cat.model.value.entries.find(e => e.meta.kind === "shuffle")
		if (!vendor) throw new Error("no vendor entry")
		browser.vm.$emit("pick", vendor)
		await flushPromises()
		expect(w.find(".rb-picker-refusal").text()).toBe("That's a Shuffle app action: add it from Apps & Actions instead.")
		// a stronger label needs another block type
		browser.vm.$emit("pick", entryOf(cat, ISOLATE_KEY))
		await flushPromises()
		expect(w.find(".rb-picker-refusal").text()).toContain("needs a Shuffle block that needs approval")
		// another read label of the category applies, after the arguments' confirm
		const own = entryOf(cat, `shuffle-any:${CUSTOMER}:edr:get process tree`)
		browser.vm.$emit("pick", own)
		await flushPromises()
		const cont = w.findAll("button").find(b => b.text() === "Continue")
		await cont?.trigger("click")
		await flushPromises()
		expect(setLiteral).toHaveBeenCalledWith(expect.anything(), "action", "label:Get process tree")
		expect(selected.value.data.bindings).toEqual({
			app_id: "category:EDR",
			action: "label:Get process tree",
			credential_id: "",
			arguments: "{}",
			"arg._value": { entity: "host" }
		})
		w.unmount()
	})

	it("with only the value held, a label switch asks no confirm", async () => {
		const cat = catOf()
		const { ctx, selected } = stub(anyNode("shuffle_action_read", { ...ISOLATE, action: "label:Search Hosts", "arg._value": "web-01" }), cat)
		const w = render(ctx)
		await flushPromises()
		await w.findAll(".rb-link-btn").find(b => b.text() === "Change action")?.trigger("click")
		await flushPromises()
		w.findComponent({ name: "AppsBrowser" }).vm.$emit("pick", entryOf(cat, `shuffle-any:${CUSTOMER}:edr:get process tree`))
		await flushPromises()
		expect(w.find(".rb-picker-confirm").exists()).toBe(false)
		expect(selected.value.data.bindings.action).toBe("label:Get process tree")
		expect(selected.value.data.bindings["arg._value"]).toBe("web-01")
		w.unmount()
	})

	it("the read label's card shows its read risk", async () => {
		const cat = catOf()
		const { ctx } = stub(anyNode("shuffle_action_read", { ...ISOLATE, action: "label:search_hosts" }), cat)
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".rb-action-name").text()).toBe(entryOf(cat, SEARCH_HOSTS_KEY).displayName)
		expect(w.text()).toContain("Resolves now to CrowdStrike › search_hosts")
		expect(categoriesAnswer()[0].labels?.length).toBe(5)
		w.unmount()
	})
	it("a change block takes a read label and keeps its stronger type (the backend refuses only a weaker one)", async () => {
		const cat = catOf()
		const { ctx, selected } = stub(anyNode("shuffle_action_change", { ...ISOLATE, "arg._value": "web-01" }), cat)
		const w = render(ctx)
		await flushPromises()
		await w.findAll(".rb-link-btn").find(b => b.text() === "Change action")?.trigger("click")
		await flushPromises()
		w.findComponent({ name: "AppsBrowser" }).vm.$emit("pick", entryOf(cat, SEARCH_HOSTS_KEY))
		await flushPromises()
		expect(w.find(".rb-picker-refusal").exists()).toBe(false)
		expect(selected.value.data.def.type).toBe("shuffle_action_change")
		expect(selected.value.data.bindings.action).toBe("label:Search Hosts")
		expect(selected.value.data.bindings["arg._value"]).toBe("web-01")
		w.unmount()
	})

	it("an unlisted label on a category with no usable tool blames the missing tool, not the label", async () => {
		const network = stub(anyNode("shuffle_action_change", { app_id: "category:Network", action: "label:Quarantine file", credential_id: "", arguments: "{}" }), catOf())
		let w = render(network.ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe("No tool chosen in Shuffle for Network")
		expect(w.find("[data-test='any-tool-next-step']").text()).toContain("Choose a Network tool in the customer's Shuffle")
		w.unmount()
		const iam = stub(anyNode("shuffle_action_change", { app_id: "category:IAM", action: "label:Reset password", credential_id: "", arguments: "{}" }), catOf())
		w = render(iam.ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe("Chosen app not activated: Okta isn't activated in this customer's Shuffle")
		expect(w.find("[data-test='any-tool-next-step']").text()).toContain("Activate Okta in the customer's Shuffle")
		w.unmount()
	})

	it("an ambiguous label says what to do about it in the block", async () => {
		const { ctx } = stub(anyNode("shuffle_action_change", { ...ISOLATE, action: "label:List Alerts" }), catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.text()).toContain("Ambiguous: several actions of CrowdStrike carry this label")
		expect(w.find("[data-test='any-tool-next-step']").text()).toBe(
			"Several actions match: delete this block and add the specific CrowdStrike action from Apps & Actions."
		)
		expect(w.text()).not.toContain("until the customer's Shuffle has")
		w.unmount()
	})

	it("a resolved label shows no next step", async () => {
		const { ctx } = stub(anyNode("shuffle_action_change", { ...ISOLATE }), catOf())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='any-tool-next-step']").exists()).toBe(false)
		w.unmount()
	})
})
