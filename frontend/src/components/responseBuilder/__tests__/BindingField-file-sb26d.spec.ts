/**
 * SB-26D: "Read a Shuffle file"'s file id is chosen while building the playbook, so the Source control closes Run input
 * and Current item there (an already chosen one stays selectable, so it can be changed away), with why on screen;
 * Value and Block output stay usable (the server judges a block's output by its taint). Other blocks are unchanged. The
 * datapath picker says ahead of time that an untrusted output is refused for the file id, in the server's words.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeInputDef, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BindingField from "../BindingField.vue"
import DatapathPicker from "../DatapathPicker.vue"
import { FILE_SOURCE_HINT, FILE_UNTRUSTED_ID } from "../shuffleFiles"
import { datastoreReadDef } from "./fixtures/shuffleDatastore"
import { FILE_A, FILE_ID_HELP, fileReadDef } from "./fixtures/shuffleFiles"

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
	const ctx = fieldCtx()
	const w = mount(BindingField, { props: { input, node, pickers: null }, global: { provide: { [BuilderKey]: ctx } } })
	return { w, ctx }
}

function sourceButton(w: ReturnType<typeof field>["w"], label: string) {
	const b = w.findAll(".rb-bf-source button").find(x => x.text().trim() === label)
	if (!b) throw new Error(`no ${label} button`)
	return b
}

describe("bindingField for a Shuffle file id (SB-26D)", () => {
	it("closes Run input and Current item, with why on screen and to a screen reader", async () => {
		const def = fileReadDef()
		const { w, ctx } = field(builderNode("f", def, { file_id: "" }, { node: "vt", path: "" }), inputOf(def, "file_id"))
		const hint = w.find("[data-test='bf-file-id-only']")
		expect(hint.text()).toBe(`${FILE_SOURCE_HINT}.`)
		const hintId = hint.attributes("id")
		expect(hintId).toBeTruthy()
		for (const label of ["Run input", "Current item"]) {
			const b = sourceButton(w, label)
			expect(b.attributes("disabled"), label).toBeUndefined()
			expect(b.attributes("aria-disabled"), label).toBe("true")
			expect(b.attributes("aria-describedby"), label).toBe(hintId)
			expect(b.attributes("title"), label).toBe(FILE_SOURCE_HINT)
			await b.trigger("click")
		}
		expect(ctx.onBindSelect).not.toHaveBeenCalled()
		expect(sourceButton(w, "Value").attributes("aria-disabled")).toBeUndefined()
		expect(sourceButton(w, "Block output").attributes("aria-disabled")).toBeUndefined()
		expect(sourceButton(w, "Block output").attributes("disabled")).toBeUndefined()
		await sourceButton(w, "Block output").trigger("click")
		expect(ctx.onBindSelect).toHaveBeenCalledTimes(1)
	})

	it("shows the server's help: the file is chosen while building the playbook", () => {
		const def = fileReadDef()
		const { w } = field(builderNode("f", def, { file_id: FILE_A }), inputOf(def, "file_id"))
		expect(w.find(".rb-bf-help").text()).toBe(FILE_ID_HELP)
		expect(FILE_ID_HELP).toContain("chosen while building the playbook")
		expect(w.find("[data-test='bf-literal-or-entity']").exists()).toBe(false)
	})

	it("keeps an alert entity already chosen selectable, so it can be changed away", () => {
		const def = fileReadDef()
		const { w } = field(builderNode("f", def, { file_id: { entity: "hostname" } }), inputOf(def, "file_id"))
		expect(sourceButton(w, "Run input").attributes("aria-disabled")).toBeUndefined()
		expect(sourceButton(w, "Run input").attributes("aria-pressed")).toBe("true")
		expect(sourceButton(w, "Current item").attributes("aria-disabled")).toBe("true")
	})

	it("points the typed value's box at a note about it (describedBy)", () => {
		const def = fileReadDef()
		const ctx = fieldCtx()
		const node = builderNode("f", def, { file_id: "nope" })
		const w = mount(BindingField, { props: { input: inputOf(def, "file_id"), node, pickers: null, describedBy: "err-1" }, global: { provide: { [BuilderKey]: ctx } } })
		// RB-33: the caller's note comes first; the input's help is tied as well
		expect((w.find("textarea").attributes("aria-describedby") ?? "").split(" ")[0]).toBe("err-1")
		const plain = mount(BindingField, { props: { input: inputOf(def, "file_id"), node, pickers: null }, global: { provide: { [BuilderKey]: ctx } } })
		expect((plain.find("textarea").attributes("aria-describedby") ?? "").split(" ")).not.toContain("err-1")
		w.unmount()
		plain.unmount()
	})

		it("leaves another block's inputs alone", () => {
		const def = datastoreReadDef()
		const { w } = field(builderNode("rd", def, { key: "" }, { node: "vt", path: "" }), inputOf(def, "key"))
		expect(sourceButton(w, "Run input").attributes("aria-disabled")).toBeUndefined()
		expect(sourceButton(w, "Current item").attributes("aria-disabled")).toBeUndefined()
		expect(w.find("[data-test='bf-file-id-only']").exists()).toBe(false)
	})
})

describe("datapathPicker on a Shuffle file id (SB-26D)", () => {
	beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
	afterEach(() => vi.unstubAllGlobals())

	it("tags an untrusted output 'Untrusted: refused here' with the server's reason", () => {
		const def = fileReadDef()
		const node = builderNode("f", def, { file_id: "" })
		const vt = builderNode("vt", VT_DEF)
		const ctx = {
			nodes: ref([node, vt]),
			edges: ref([]),
			nodeLabels: ref({ vt: "virustotal_reputation_1", f: "f" }),
			entities: reactive({ ip: "", hostname: "" }),
			ENTITY_TYPES,
			onBindSelect: vi.fn(),
			setNodeRefPath: vi.fn(),
			setItemRefPath: vi.fn(),
			setForeachNode: vi.fn(),
			setForeachPath: vi.fn()
		}
		const w = mount(DatapathPicker, { props: { node, input: inputOf(def, "file_id"), mode: "input" }, global: { provide: { [BuilderKey]: ctx } } })
		const tag = w.find("[data-test='dp-untrusted']")
		expect(tag.text()).toBe("Untrusted: refused here")
		expect(tag.attributes("title")).toBe(FILE_UNTRUSTED_ID)
	})
})
