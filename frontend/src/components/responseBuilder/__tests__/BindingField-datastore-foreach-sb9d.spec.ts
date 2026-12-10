/**
 * SB-9D: a datastore read looping over a list never lists its category, so its Read select closes "Every key of the
 * category" while it loops (a current list value stays selected); the option is open again when it doesn't loop, and
 * a write's selects are untouched.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeInputDef, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BindingField from "../BindingField.vue"
import { DATASTORE_MODE_LIST_CLOSED_SUFFIX } from "../shuffleDatastore"
import { datastoreReadDef } from "./fixtures/shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

function builderNode(def: PlaybookNodeType, bindings: Record<string, PlaybookBinding>, foreach: BuilderNode["data"]["foreach"] = null): BuilderNode {
	return { id: "ds", type: "playbook", position: { x: 0, y: 0 }, data: { def, bindings, result: null, params: {}, foreach } }
}

function inputOf(def: PlaybookNodeType, name: string): PlaybookNodeInputDef {
	const i = def.inputs.find(x => x.name === name)
	if (!i) throw new Error(`no input ${name}`)
	return i
}

function fieldCtx() {
	return {
		ENTITY_TYPES: [],
		entities: {},
		nodeLabels: ref({}),
		bindingSelectValue: () => "__literal__",
		bindingOptions: () => [],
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

function options(node: BuilderNode): { value: string; label?: string; disabled?: boolean; selected: boolean }[] {
	const def = node.data.def
	const w = mount(BindingField, { props: { input: inputOf(def, "mode"), node, pickers: null }, global: { provide: { [BuilderKey]: fieldCtx() } } })
	const select = w.findComponent(NSelect)
	const opts = (select.props("options") ?? []) as { value: string; label?: string; disabled?: boolean }[]
	const value = select.props("value")
	w.unmount()
	return opts.map(o => ({ ...o, selected: o.value === value }))
}

describe("bindingField: the Read select in a for-each (SB-9D)", () => {
	it("closes the list option while the read loops, keeping a current list value selected", () => {
		const looping = options(builderNode(datastoreReadDef(), { mode: "list" }, { node: "l", path: "items" }))
		expect(looping.find(o => o.value === "list")).toMatchObject({ disabled: true, selected: true })
		expect(looping.find(o => o.value === "key")?.disabled).toBeUndefined()
	})

	it("says why beside the closed option", () => {
		const looping = options(builderNode(datastoreReadDef(), { mode: "key" }, { node: "l", path: "items" }))
		const list = looping.find(o => o.value === "list")
		expect(list?.disabled).toBe(true)
		expect(list?.label?.endsWith(DATASTORE_MODE_LIST_CLOSED_SUFFIX)).toBe(true)
		expect(looping.find(o => o.value === "key")?.label).not.toContain(DATASTORE_MODE_LIST_CLOSED_SUFFIX)
		const plain = options(builderNode(datastoreReadDef(), { mode: "key" }))
		expect(plain.every(o => !o.label?.includes(DATASTORE_MODE_LIST_CLOSED_SUFFIX))).toBe(true)
	})

	it("leaves it open when the read doesn't loop", () => {
		const plain = options(builderNode(datastoreReadDef(), { mode: "key" }))
		expect(plain.every(o => !o.disabled)).toBe(true)
		expect(plain.map(o => o.value)).toEqual(["key", "list"])
	})
})
