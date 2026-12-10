/**
 * SB-5D: a datastore block's category takes a typed value or an alert entity only (the server's literal_or_entity_only),
 * so the Source control offers neither Block output nor Current item there (unless one is already chosen, so it can be
 * changed away); its key keeps them. The datapath picker says ahead of time that an untrusted output is refused for a
 * datastore key, and keeps "Untrusted output" everywhere else.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeInputDef, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BindingField from "../BindingField.vue"
import DatapathPicker from "../DatapathPicker.vue"
import DatastoreFieldNotes from "../DatastoreFieldNotes.vue"
import { DATASTORE_UNTRUSTED_ID, LITERAL_OR_ENTITY_HINT } from "../shuffleDatastore"
import { datastoreReadDef, datastoreWriteDef } from "./fixtures/shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const ENTITY_TYPES = [
	{ key: "ip", label: "IP", placeholder: "IP address" },
	{ key: "hostname", label: "Host", placeholder: "hostname" }
]

const VT_DEF: PlaybookNodeType = {
	type: "virustotal_ioc",
	label: "virustotal_ioc",
	category: "enrichment",
	description: "",
	inputs: [],
	required_scopes: ["analyst"],
	output_kind: "generic",
	risk: "read",
	taint: "untrusted"
}

function builderNode(id: string, def: PlaybookNodeType, bindings: Record<string, PlaybookBinding> = {}, foreach: BuilderNode["data"]["foreach"] = null): BuilderNode {
	return { id, type: "playbook", position: { x: 0, y: 0 }, data: { def, bindings, result: null, params: {}, foreach } }
}

function inputOf(def: PlaybookNodeType, name: string): PlaybookNodeInputDef {
	const i = def.inputs.find(x => x.name === name)
	if (!i) throw new Error(`no input ${name}`)
	return i
}

function bindingSelectValue(n: BuilderNode, name: string): string {
	const b = n.data.bindings[name]
	if (b && typeof b === "object" && "entity" in b) return b.entity
	if (b && typeof b === "object" && "node" in b) return `__node__:${b.node}`
	if (b && typeof b === "object" && "item" in b) return "__item__"
	return "__literal__"
}

function fieldCtx() {
	return {
		ENTITY_TYPES,
		entities: {},
		nodeLabels: ref({ vt: "virustotal_reputation_1" }),
		bindingSelectValue,
		bindingOptions: () => [{ key: "__nodes__", children: [{ label: "Output of vt", value: "__node__:vt" }] }],
		onBindSelect: vi.fn(),
		literalValue: (n: BuilderNode, name: string) => {
			const b = n.data.bindings[name]
			return typeof b === "string" ? b : ""
		},
		setLiteral: vi.fn(),
		nodeRefPath: () => "",
		setNodeRefPath: vi.fn(),
		itemRefPath: () => "",
		setItemRefPath: vi.fn()
	}
}

function field(node: BuilderNode, input: PlaybookNodeInputDef) {
	return mount(BindingField, { props: { input, node, pickers: null }, global: { provide: { [BuilderKey]: fieldCtx() } } })
}

function sourceButton(w: ReturnType<typeof field>, label: string) {
	const b = w.findAll(".rb-bf-source button").find(x => x.text().trim() === label)
	if (!b) throw new Error(`no ${label} button`)
	return b
}

describe("bindingField for a datastore category (SB-5D)", () => {
	it("offers neither Block output nor Current item for the category, with why on screen and to a screen reader", async () => {
		const def = datastoreWriteDef()
		const node = builderNode("wr", def, { category: "" }, { node: "vt", path: "" })
		const ctx = fieldCtx()
		const w = mount(BindingField, { props: { input: inputOf(def, "category"), node, pickers: null }, global: { provide: { [BuilderKey]: ctx } } })
		const hint = w.find("[data-test='bf-literal-or-entity']")
		expect(hint.exists()).toBe(true)
		expect(hint.text()).toBe(`${LITERAL_OR_ENTITY_HINT}.`)
		const hintId = hint.attributes("id")
		expect(hintId).toBeTruthy()
		for (const label of ["Block output", "Current item"]) {
			const b = sourceButton(w, label)
			// focusable (not `disabled`), marked aria-disabled and described by the visible hint
			expect(b.attributes("disabled"), label).toBeUndefined()
			expect(b.attributes("aria-disabled"), label).toBe("true")
			expect(b.attributes("aria-describedby"), label).toBe(hintId)
			expect(b.attributes("title")).toBe(LITERAL_OR_ENTITY_HINT)
			await b.trigger("click")
		}
		expect(ctx.onBindSelect).not.toHaveBeenCalled()
		expect(sourceButton(w, "Value").attributes("aria-disabled")).toBeUndefined()
		expect(sourceButton(w, "Run input").attributes("aria-disabled")).toBeUndefined()
	})

	it("keeps an already chosen block output selectable, so it can be changed away", () => {
		const def = datastoreReadDef()
		const node = builderNode("rd", def, { category: { node: "vt", path: "x" } })
		const w = field(node, inputOf(def, "category"))
		expect(sourceButton(w, "Block output").attributes("disabled")).toBeUndefined()
		expect(sourceButton(w, "Block output").attributes("aria-disabled")).toBeUndefined()
		expect(sourceButton(w, "Current item").attributes("aria-disabled")).toBe("true")
	})

	it("leaves the key's sources alone", () => {
		const def = datastoreWriteDef()
		const node = builderNode("wr", def, { key: "" }, { node: "vt", path: "" })
		const w = field(node, inputOf(def, "key"))
		expect(sourceButton(w, "Block output").attributes("disabled")).toBeUndefined()
		expect(sourceButton(w, "Current item").attributes("disabled")).toBeUndefined()
		expect(sourceButton(w, "Current item").attributes("aria-disabled")).toBeUndefined()
		expect(w.find("[data-test='bf-literal-or-entity']").exists()).toBe(false)
	})

	it("another block's unavailable source keeps a plain disabled button", () => {
		const def = datastoreWriteDef()
		const node = builderNode("wr", def, { key: "" })
		const w = field(node, inputOf(def, "key"))
		expect(sourceButton(w, "Current item").attributes("disabled")).toBeDefined()
		expect(sourceButton(w, "Current item").attributes("aria-disabled")).toBeUndefined()
	})
})

describe("bindingField with the datastore notes: each rule said once (SB-5D)", () => {
	function withNotes(def: PlaybookNodeType, name: string, bindings: Record<string, PlaybookBinding>) {
		const node = builderNode("ds", def, bindings)
		const Both = defineComponent({
			setup: () => () =>
				h("div", [
					h(BindingField, { input: inputOf(def, name), node, pickers: null }),
					h(DatastoreFieldNotes, { nodeType: def.type, inputName: name, bindings: node.data.bindings })
				])
		})
		return mount(Both, { global: { provide: { [BuilderKey]: fieldCtx() } } })
	}
	function count(text: string, part: string): number {
		return text.split(part).length - 1
	}

	it("the key, category and value rules appear once: the server's help, never a second copy", () => {
		const write = datastoreWriteDef()
		const key = withNotes(write, "key", { key: "isolated:WIN-01" }).text()
		expect(count(key, "1 to 128 letters")).toBe(1)
		expect(count(key, "1–128")).toBe(0)
		const category = withNotes(write, "category", { category: "" }).text()
		expect(count(category, "copilot_ followed by")).toBe(1)
		expect(count(category, "lower case")).toBe(1)
		const value = withNotes(write, "value", { value: "abc" }).text()
		expect(count(value, "64 KB")).toBe(2) // the server's help, and the byte counter's "(64 KB, UTF-8)"
		expect(count(value, "template syntax")).toBe(1)
		expect(count(value, "secret")).toBe(1)
		const read = withNotes(datastoreReadDef(), "key", { key: "seen:1" }).text()
		expect(count(read, "1 to 128 letters")).toBe(1)
	})
})

describe("datapathPicker on a datastore key (SB-5D)", () => {
	beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
	afterEach(() => vi.unstubAllGlobals())

	function picker(node: BuilderNode, input: PlaybookNodeInputDef) {
		const vt = builderNode("vt", VT_DEF)
		const ctx = {
			nodes: ref([node, vt]),
			edges: ref([]),
			nodeLabels: ref({ vt: "virustotal_reputation_1", [node.id]: node.id }),
			entities: reactive({ ip: "", hostname: "" }),
			ENTITY_TYPES,
			onBindSelect: vi.fn(),
			setNodeRefPath: vi.fn(),
			setItemRefPath: vi.fn(),
			setForeachNode: vi.fn(),
			setForeachPath: vi.fn()
		}
		return mount(DatapathPicker, { props: { node, input, mode: "input" }, global: { provide: { [BuilderKey]: ctx } } })
	}

	it("tags an untrusted output 'Untrusted: refused here' for a datastore key", () => {
		const def = datastoreReadDef()
		const w = picker(builderNode("rd", def, { key: "" }), inputOf(def, "key"))
		const tag = w.find("[data-test='dp-untrusted']")
		expect(tag.text()).toBe("Untrusted: refused here")
		expect(tag.attributes("title")).toBe(DATASTORE_UNTRUSTED_ID)
	})

	it("keeps 'Untrusted output' for a datastore value", () => {
		const def = datastoreWriteDef()
		const w = picker(builderNode("wr", def, { value: "" }), inputOf(def, "value"))
		const tag = w.find("[data-test='dp-untrusted']")
		expect(tag.text()).toBe("Untrusted output")
		expect(tag.attributes("title")).toBeUndefined()
	})
})
