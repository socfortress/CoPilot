/**
 * DE-5: the canvas wiring and keyboard reach of a card's action button. The builder functions are covered by
 * cardActionsWiring-de5.spec.ts and the component's emits by PlaybookNode-actions-de5.spec.ts; this file pins the
 * three bindings in ResponseBuilder.vue that join them (a misnamed one would leave the feature dead with every other
 * test green), and that Enter on a focused card button is left to the button: the builder's shortcut handler
 * doesn't claim it, and Vue Flow skips `.nokey` targets.
 */
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import PlaybookNode from "@/components/responseBuilder/PlaybookNode.vue"
import { claims, focusKind, resolveShortcut } from "@/components/responseBuilder/shortcuts"
import TerminalNode from "@/components/responseBuilder/TerminalNode.vue"
import viewSrc from "../ResponseBuilder.vue?raw"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", setup: () => () => h("span", { class: "handle-stub" }) }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i") })
}))

const DEF: PlaybookNodeType = {
	type: "comment_alert",
	label: "Comment on alert",
	category: "response",
	description: "Add a comment",
	icon: "carbon:chat",
	inputs: [],
	required_scopes: [],
	output_kind: "result",
	risk: "write"
}

// The opening tags in the template: <VueFlow ...> has no ">" inside its attributes, <PlaybookNode .../> self-closes.
const VUE_FLOW_TAG = viewSrc.match(/<VueFlow\b[^>]*>/)?.[0] ?? ""
const PLAYBOOK_NODE_TAG = viewSrc.match(/<PlaybookNode\b[\s\S]*?\/>/)?.[0] ?? ""

describe("responseBuilder.vue wires the card actions (DE-5)", () => {
	it("vueFlow sends a node double-click to onNodeDoubleClick", () => {
		expect(VUE_FLOW_TAG).toContain('@node-double-click="onNodeDoubleClick"')
	})
	it("playbookNode's open-config (Review approval, Answer) and view-results reach openBlockDecision and openBlockResults", () => {
		// a card's decision is taken in the Run pane (openBlockDecision), never in the block's settings (openBlockConfig)
		expect(PLAYBOOK_NODE_TAG).toContain('@open-config="openBlockDecision"')
		expect(PLAYBOOK_NODE_TAG).not.toContain("openBlockConfig")
		expect(PLAYBOOK_NODE_TAG).toContain('@view-results="openBlockResults"')
	})
	it("the three handlers are taken from the builder", () => {
		for (const name of ["onNodeDoubleClick", "openBlockDecision", "openBlockResults"]) expect(viewSrc).toContain(`\t${name},`)
	})
})

describe("the card's action button and the keyboard (DE-5)", () => {
	function mounted() {
		const result: PlaybookNodeRun = { node_id: "n1", node_type: DEF.type, status: "ok", summary: "Done" }
		const Host = defineComponent({
			setup: () => () => h("div", { class: "vue-flow" }, [h(PlaybookNode, { id: "n1", data: { def: DEF, bindings: {}, result } })])
		})
		return mount(Host, { attachTo: document.body })
	}

	it("is focusable, and focused it reads as a canvas control, where Enter is the button's, not the builder's", () => {
		const w = mounted()
		const btn = w.get("[data-test=pb-act-results]").element as HTMLButtonElement
		btn.focus()
		expect(document.activeElement).toBe(btn)
		expect(btn.tabIndex).toBe(0)
		const focus = focusKind(document.activeElement, document.body)
		expect(focus).toBe("canvas-control")
		const enter = resolveShortcut(new KeyboardEvent("keydown", { key: "Enter" }))
		expect(enter?.id).toBe("enter-config")
		expect(claims("enter-config", focus, false)).toBe(false)
		expect(claims("nav-next", focus, false)).toBe(false)
		w.unmount()
	})

	it("carries nokey, so Vue Flow's own key handling skips it", () => {
		const w = mounted()
		expect(w.get("[data-test=pb-act-results]").classes()).toContain("nokey")
		w.unmount()
	})

	it("its accessible name starts with the visible label and names the block", () => {
		const w = mounted()
		const btn = w.get("[data-test=pb-act-results]")
		expect(btn.attributes("aria-label")).toBe("View results: Comment on alert")
		expect(btn.attributes("aria-label")?.startsWith(btn.text())).toBe(true)
		w.unmount()
	})
})

describe("start's '+' keeps its double-click (DE-5)", () => {
	it("a double-click on it never reaches the node wrapper, so it never opens Start's run inputs", async () => {
		const onDbl = vi.fn()
		const Host = defineComponent({
			setup: () => () => h("div", { onDblclick: onDbl }, [h(TerminalNode, { id: "__start__", data: { kind: "start" } })])
		})
		const w = mount(Host)
		await w.get(".tn-add").trigger("dblclick")
		expect(onDbl).not.toHaveBeenCalled()
	})
})
