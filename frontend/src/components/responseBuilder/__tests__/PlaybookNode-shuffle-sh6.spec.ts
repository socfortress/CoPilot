/**
 * SH6: a starter template's Shuffle block on the canvas. Its app (or workflow) is named by name (`name:<App>`, resolved
 * per customer at launch): the card reads it as that name, matched at launch, never the raw ref.
 */
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import PlaybookNode from "../PlaybookNode.vue"
import { shuffleDefs } from "./fixtures/shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String, style: [String, Object] }, setup: () => () => h("span") }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))

function defOf(type: string): PlaybookNodeType {
	const d = shuffleDefs().find(x => x.type === type)
	if (!d) throw new Error(`no def ${type}`)
	return d
}

function card(type: string, bindings: Record<string, PlaybookBinding>) {
	return mount(PlaybookNode, { props: { id: "n1", data: { def: defOf(type), bindings, result: null } } })
}

describe("playbookNode: a name:<App> Shuffle block (SH6)", () => {
	it("reads the app's name, matched at launch, never the raw name: ref", () => {
		const w = card("shuffle_action_write", { app_id: "name:IRIS_v2", action: "create_case", credential_id: "", arguments: "" })
		expect(w.text()).toContain("IRIS_v2 (matched in the customer's Shuffle at launch)")
		expect(w.text()).not.toContain("name:")
	})

	it("a workflow named by name reads as that workflow", () => {
		const w = card("shuffle_workflow_read", { workflow_id: "name:Enrich IP", execution_argument: "" })
		expect(w.text()).toContain("Enrich IP")
		expect(w.text()).not.toContain("name:")
	})

	it("a long, untrusted app name is shown whole, as text", () => {
		const name = `<b>${"Very long Shuffle app name ".repeat(6)}</b>`
		const w = card("shuffle_action_write", { app_id: `name:${name}`, action: "create_case", credential_id: "", arguments: "" })
		expect(w.find("b").exists()).toBe(false)
		expect(w.text().replace(/\s+/g, " ")).toContain(name.replace(/\s+/g, " ").trim())
		expect(w.text()).not.toContain("…")
	})
})
