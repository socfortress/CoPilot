/**
 * PB-11: inputs the server refuses any block's output or current item for. A change action's host or IP
 * (`change_target_binding`) and a Prompt's question or options (`literal_or_entity_only`) now close "Block output" and
 * "Current item" like a datastore category: in BindingField (aria-disabled, the reason on screen) and in the datapath
 * picker (every block row disabled with the reason, no Current item group, never opened at the bound block's fields).
 * Other inputs of the same blocks, and the same inputs of a block that changes nothing, stay open.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeInputDef, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BindingField from "../BindingField.vue"
import DatapathPicker from "../DatapathPicker.vue"
import { LITERAL_OR_ENTITY_HINT } from "../shuffleDatastore"
import { CHANGE_TARGET_HINT, CLOSED_ROW_TAG, closedSourceHint, PROMPT_SOURCE_HINT } from "../sourceRules"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const ENTITY_TYPES = [
	{ key: "ip", label: "IP", placeholder: "IP address" },
	{ key: "hostname", label: "Host", placeholder: "hostname" }
]

function def(type: string, risk: string, inputs: PlaybookNodeInputDef[]): PlaybookNodeType {
	return {
		type,
		label: type,
		category: "response",
		description: "",
		inputs,
		required_scopes: ["analyst"],
		output_kind: "generic",
		risk,
		taint: risk === "read" ? "untrusted" : "trusted"
	}
}

const HOST: PlaybookNodeInputDef = { name: "hostname", label: "Host", kind: "entity", entity_type: "hostname", required: true }
const IP: PlaybookNodeInputDef = { name: "ip", label: "IP", kind: "entity", entity_type: "ip", required: false }
const COMMAND: PlaybookNodeInputDef = { name: "command", label: "Command", kind: "literal", required: true }
const QUARANTINE = def("quarantine", "change", [HOST])
const COMMAND_DEF = def("velociraptor_command", "change", [HOST, COMMAND])
const BLOCK_IP = def("block_ip", "change", [IP])
const AGENT_INFO = def("agent_info", "read", [HOST, IP])
const PROMPT = def("prompt", "prompt", [
	{ name: "question", label: "Question", kind: "literal", required: true },
	{ name: "options", label: "Options", kind: "literal", required: false },
	{ name: "timeout_minutes", label: "Timeout", kind: "literal", required: false }
])
const VT = def("virustotal_ioc", "read", [])

function builderNode(id: string, d: PlaybookNodeType, bindings: Record<string, PlaybookBinding> = {}, foreach: BuilderNode["data"]["foreach"] = null): BuilderNode {
	return { id, type: "playbook", position: { x: 0, y: 0 }, data: { def: d, bindings, result: null, params: {}, foreach } }
}

function inputOf(d: PlaybookNodeType, name: string): PlaybookNodeInputDef {
	const i = d.inputs.find(x => x.name === name)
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

function sourceButton(w: ReturnType<typeof mount>, label: string) {
	const b = w.findAll(".rb-bf-source button").find(x => x.text().trim() === label)
	if (!b) throw new Error(`no ${label} button`)
	return b
}

describe("closedSourceHint (PB-11)", () => {
	it("closes a change action's host and IP, a Prompt's question and options, and a datastore category", () => {
		expect(closedSourceHint("quarantine", "change", "hostname")).toBe(CHANGE_TARGET_HINT)
		expect(closedSourceHint("velociraptor_command", "change", "ip")).toBe(CHANGE_TARGET_HINT)
		expect(closedSourceHint("prompt", "prompt", "question")).toBe(PROMPT_SOURCE_HINT)
		expect(closedSourceHint("prompt", "prompt", "options")).toBe(PROMPT_SOURCE_HINT)
		expect(closedSourceHint("shuffle_datastore_write", "write", "category")).toBe(LITERAL_OR_ENTITY_HINT)
	})

	it("leaves every other input open", () => {
		expect(closedSourceHint("velociraptor_command", "change", "command")).toBeNull()
		expect(closedSourceHint("agent_info", "read", "hostname")).toBeNull()
		expect(closedSourceHint("alert_comment", "write", "ip")).toBeNull()
		expect(closedSourceHint("prompt", "prompt", "timeout_minutes")).toBeNull()
		expect(closedSourceHint("format", "read", "question")).toBeNull()
		expect(closedSourceHint(undefined, undefined, undefined)).toBeNull()
	})

	it("says each reason in whole sentences, never cut", () => {
		for (const text of [CHANGE_TARGET_HINT, PROMPT_SOURCE_HINT]) {
			expect(text.startsWith("Only a typed value or an alert entity:")).toBe(true)
			expect(text).not.toContain("…")
			expect(text).not.toContain("...")
		}
	})
})

describe("bindingField closes Block output and Current item where the server refuses them (PB-11)", () => {
	const CASES: [string, PlaybookNodeType, string, string][] = [
		["Quarantine host's Host", QUARANTINE, "hostname", CHANGE_TARGET_HINT],
		["Run command's Host", COMMAND_DEF, "hostname", CHANGE_TARGET_HINT],
		["Block IP's IP", BLOCK_IP, "ip", CHANGE_TARGET_HINT],
		["Prompt's Question", PROMPT, "question", PROMPT_SOURCE_HINT],
		["Prompt's Options", PROMPT, "options", PROMPT_SOURCE_HINT]
	]
	for (const [name, d, input, hint] of CASES) {
		it(`${name}: both sources aria-disabled, the reason on screen, a click writes nothing`, async () => {
			const node = builderNode("x", d, {}, { node: "vt", path: "" })
			const ctx = fieldCtx()
			const w = mount(BindingField, { props: { input: inputOf(d, input), node, pickers: null }, global: { provide: { [BuilderKey]: ctx } } })
			const note = w.find("[data-test='bf-literal-or-entity']")
			expect(note.exists()).toBe(true)
			expect(note.text()).toBe(`${hint}.`)
			for (const label of ["Block output", "Current item"]) {
				const b = sourceButton(w, label)
				expect(b.attributes("aria-disabled"), label).toBe("true")
				expect(b.attributes("aria-describedby"), label).toBe(note.attributes("id"))
				expect(b.attributes("title"), label).toBe(hint)
				await b.trigger("click")
			}
			expect(ctx.onBindSelect).not.toHaveBeenCalled()
			for (const label of ["Run input", "Value"]) expect(sourceButton(w, label).attributes("aria-disabled"), label).toBeUndefined()
		})
	}

	it("keeps the sources open on a block that changes nothing, and on a change block's other inputs", () => {
		for (const [d, input] of [
			[AGENT_INFO, "hostname"],
			[AGENT_INFO, "ip"],
			[COMMAND_DEF, "command"],
			[PROMPT, "timeout_minutes"]
		] as const) {
			const node = builderNode("x", d, {}, { node: "vt", path: "" })
			const w = mount(BindingField, { props: { input: inputOf(d, input), node, pickers: null }, global: { provide: { [BuilderKey]: fieldCtx() } } })
			expect(w.find("[data-test='bf-literal-or-entity']").exists(), input).toBe(false)
			expect(sourceButton(w, "Block output").attributes("disabled"), input).toBeUndefined()
			expect(sourceButton(w, "Block output").attributes("aria-disabled"), input).toBeUndefined()
		}
	})

	it("an already chosen block output stays selectable, so it can be changed away", () => {
		const node = builderNode("q", QUARANTINE, { hostname: { node: "vt", path: "host" } })
		const w = mount(BindingField, { props: { input: inputOf(QUARANTINE, "hostname"), node, pickers: null }, global: { provide: { [BuilderKey]: fieldCtx() } } })
		expect(sourceButton(w, "Block output").attributes("aria-disabled")).toBeUndefined()
		expect(sourceButton(w, "Current item").attributes("aria-disabled")).toBe("true")
	})
})

describe("datapathPicker on an input that takes no block's output (PB-11)", () => {
	beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
	afterEach(() => vi.unstubAllGlobals())

	function picker(node: BuilderNode, input: PlaybookNodeInputDef) {
		const vt = builderNode("vt", VT)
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
		return { w: mount(DatapathPicker, { props: { node, input, mode: "input" }, global: { provide: { [BuilderKey]: ctx } } }), ctx }
	}

	for (const [name, d, input, hint] of [
		["a change action's Host", QUARANTINE, "hostname", CHANGE_TARGET_HINT],
		["a change action's IP", BLOCK_IP, "ip", CHANGE_TARGET_HINT],
		["a Prompt's Question", PROMPT, "question", PROMPT_SOURCE_HINT]
	] as const) {
		it(`${name}: every block row disabled with the reason, no Current item, a click writes nothing`, async () => {
			const { w, ctx } = picker(builderNode("x", d, {}, { node: "vt", path: "" }), inputOf(d, input))
			const rows = w.findAll(".rb-dp-row").filter(r => r.text().includes("virustotal_reputation_1"))
			expect(rows).toHaveLength(1)
			expect(rows[0].attributes("disabled")).toBeDefined()
			// the reason is said once, above the rows; each row carries a short tag pointing at it, so its name keeps the room
			const notes = w.findAll("[data-test='dp-closed-note']")
			expect(notes).toHaveLength(1)
			expect(notes[0].text()).toBe(hint)
			expect(rows[0].find("[data-test='dp-closed']").text()).toBe(CLOSED_ROW_TAG)
			expect(rows[0].text()).not.toContain(hint)
			expect(rows[0].attributes("aria-describedby")).toBe(notes[0].attributes("id"))
			expect(rows[0].find(".rb-dp-row-label").text()).toBe("virustotal_reputation_1")
			expect(w.text()).not.toContain("would create a loop")
			expect(w.text()).not.toContain("Current item field")
			await rows[0].trigger("click")
			expect(ctx.onBindSelect).not.toHaveBeenCalled()
			expect(ctx.setNodeRefPath).not.toHaveBeenCalled()
			// the run inputs stay offered
			expect(w.text()).toContain("Run inputs")
		})
	}

	it("a bound block output opens on the sources, never at the bound block's fields", () => {
		const { w } = picker(builderNode("q", QUARANTINE, { hostname: { node: "vt", path: "host" } }), inputOf(QUARANTINE, "hostname"))
		expect(w.find(".rb-dp-back").exists()).toBe(false)
		expect(w.find("[data-test='dp-closed']").exists()).toBe(true)
	})

	it("a block that changes nothing still offers its block rows and current item", () => {
		const { w } = picker(builderNode("a", AGENT_INFO, {}, { node: "vt", path: "" }), inputOf(AGENT_INFO, "hostname"))
		expect(w.find("[data-test='dp-closed']").exists()).toBe(false)
		expect(w.find("[data-test='dp-closed-note']").exists()).toBe(false)
		expect(w.text()).toContain("Current item field")
		const row = w.findAll(".rb-dp-row").find(r => r.text().includes("virustotal_reputation_1"))
		expect(row?.attributes("disabled")).toBeUndefined()
	})
})
