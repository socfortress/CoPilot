/**
 * RB-2D: BindingField's Source control offers "Current item" only when the block's loop is one the server runs. A
 * Decision, Prompt, Join or Sub-playbook given a for-each (a saved playbook from before RB-2) has no item to read, so
 * the source is off and says why in the server's words, as DatapathPicker already does; an input already reading the
 * item keeps the source selectable, so it can be changed. A block whose loop runs keeps "Current item".
 */
import type { PlaybookNodeInputDef } from "@/types/playbooks.d"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BindingField from "../BindingField.vue"
import { LOGIC_IN_FOREACH_TEXT } from "../shuffleForeach"

const LOOP = { node: "es", path: "events" }
const INPUT: PlaybookNodeInputDef = { name: "value", label: "Value", kind: "literal", required: false }

function block(type: string, bindings: FlowNode["data"]["bindings"] = {}, foreach: { node: string; path: string } | null = LOOP): FlowNode {
	return {
		id: "blk1",
		type: "playbook",
		position: { x: 0, y: 0 },
		data: {
			def: { type, label: type, category: "logic", description: "", inputs: [], required_scopes: [], output_kind: "result", risk: "read", outputs: [] },
			bindings,
			params: {},
			foreach,
			result: null
		}
	}
}

function ctx() {
	return {
		ENTITY_TYPES: [{ key: "host", label: "Host", placeholder: "hostname" }],
		entities: {},
		nodeLabels: ref({}),
		bindingSelectValue: (n: FlowNode, name: string) => {
			const b = n.data.bindings[name]
			if (b && typeof b === "object" && "item" in b) return "__item__"
			return "__literal__"
		},
		bindingOptions: () => [],
		onBindSelect: vi.fn(),
		literalValue: () => "",
		setLiteral: vi.fn(),
		nodeRefPath: () => "",
		setNodeRefPath: vi.fn(),
		nodeRefTargetFields: () => [],
		datapathSelectValue: () => null,
		datapathOptions: () => [],
		onDatapathSelect: vi.fn(),
		itemRefPath: () => "host",
		setItemRefPath: vi.fn()
	}
}

function itemButton(node: FlowNode) {
	const w = mount(BindingField, { props: { input: INPUT, node }, global: { provide: { [BuilderKey]: ctx() } } })
	const btn = w.findAll(".rb-bf-source button").find(b => b.text() === "Current item")
	if (!btn) throw new Error("no Current item button")
	return { w, btn }
}

describe("bindingField: no current item on a refused loop (RB-2D)", () => {
	it("a looped Decision, Prompt, Join or Sub-playbook: Current item is off, titled with the server's text", () => {
		for (const type of ["decision", "prompt", "join", "subplaybook"]) {
			const { w, btn } = itemButton(block(type))
			expect([type, btn.attributes("disabled")]).toEqual([type, ""])
			expect([type, btn.attributes("title")]).toEqual([type, LOGIC_IN_FOREACH_TEXT])
			w.unmount()
		}
	})

	it("an input already reading the item keeps the source selectable, so it can be changed", () => {
		const { w, btn } = itemButton(block("decision", { value: { item: "host" } }))
		expect(btn.attributes("disabled")).toBeUndefined()
		w.unmount()
	})

	it("a block whose loop runs (a Format) keeps Current item; no loop at all keeps it off with the usual hint", () => {
		const looped = itemButton(block("format"))
		expect(looped.btn.attributes("disabled")).toBeUndefined()
		looped.w.unmount()
		const unlooped = itemButton(block("decision", {}, null))
		expect(unlooped.btn.attributes("disabled")).toBe("")
		expect(unlooped.btn.attributes("title")).toBe("Only when this block runs For each")
		unlooped.w.unmount()
	})
})
