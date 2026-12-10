/**
 * CF-8: where an optional binding shows. The card's input row (blockView.inputRows → PlaybookNode) says "optional ·
 * if not run: <default>" in full; the Data tab's Inputs (ResultViewer) tag an optional input, say when it ran on its
 * default and show the canvas binding's default; the run timeline says which inputs read a default, from a live run's
 * input_sources and a dry run's data.defaulted_inputs, never from statuses. Every value is bound as text.
 */
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { bindingText, inputRows } from "../blockView"
import { DEFAULT_USED_TEXT, OPTIONAL_RUN_TAG } from "../optionalBindings"
import PlaybookNode from "../PlaybookNode.vue"
import ResultViewer from "../ResultViewer.vue"
import RunTimeline from "../RunTimeline.vue"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String, style: [String, Object] }, setup: () => () => h("span") }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: props => () => h("i", { "data-icon": props.name }) })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => vi.stubGlobal("ResizeObserver", NoResize))
afterAll(() => vi.unstubAllGlobals())

const FORMAT: PlaybookNodeType = {
	type: "format",
	label: "Format",
	category: "logic",
	description: "Format text",
	inputs: [
		{ name: "template", label: "Template", kind: "literal", required: true },
		{ name: "value1", label: "Value 1", kind: "entity", required: false, optional_allowed: true },
		{ name: "value2", label: "Value 2", kind: "entity", required: false, optional_allowed: true }
	],
	required_scopes: [],
	output_kind: "result",
	risk: "read"
}
const LABELS = { a: "lookup_a", b: "lookup_b" }
const LONG = `${"no answer from the lookup ".repeat(23)}end`

describe("blockView: the binding's optional default", () => {
	it("bindingText and inputRows carry optional and the default as text", () => {
		const view = bindingText({ node: "a", path: "text", optional: true, default: 42 }, LABELS, {})
		expect(view).toMatchObject({ kind: "node", text: "← lookup_a:text", optional: true, fallback: "42" })
		expect(bindingText({ node: "a", path: "text" }, LABELS, {})).toEqual({ kind: "node", text: "← lookup_a:text" })
		expect(bindingText({ node: "a", path: "text", optional: true }, LABELS, {}).fallback).toBe("")
		const { rows } = inputRows(
			FORMAT,
			{ template: "{value1}", value1: { node: "a", path: "text", optional: true, default: LONG }, value2: { node: "b", path: "" } },
			LABELS,
			{}
		)
		expect(rows.find(r => r.name === "value1")).toMatchObject({ optional: true, fallback: LONG })
		expect(rows.find(r => r.name === "value2")?.optional).toBeUndefined()
	})

	it("the card shows 'if not run: <default>' whole, as text, a long one behind Show all", async () => {
		expect(LONG.length).toBeGreaterThan(600)
		const w = mount(PlaybookNode, {
			props: {
				id: "f",
				data: { def: FORMAT, bindings: { template: "{value1}", value1: { node: "a", path: "text", optional: true, default: `<b>${LONG}</b>` } }, result: null },
				nodeLabels: LABELS,
				entities: {}
			}
		})
		const row = w.find("[data-test='pb-in-optional']")
		expect(row.exists()).toBe(true)
		expect(row.find(".pb-in-opt-label").text()).toBe("if not run:")
		expect(row.find(".pb-lit").text().replace(/\s+/g, " ")).toBe(`<b>${LONG}</b>`.replace(/\s+/g, " "))
		expect(row.text()).not.toContain("optional")
		expect(row.find("b").exists()).toBe(false)
		// the whole text stays in the DOM; a long default is collapsed like a long literal, and expands
		expect(row.find(".pb-lit").classes()).toContain("pb-collapsed")
		const more = row.find("[data-test='pb-in-optional-more']")
		expect(more.attributes("aria-expanded")).toBe("false")
		await more.trigger("click")
		expect(w.find("[data-test='pb-in-optional'] .pb-lit").classes()).not.toContain("pb-collapsed")
		expect(w.find("[data-test='pb-in-optional-more']").text()).toBe("Show less")
		const empty = mount(PlaybookNode, {
			props: { id: "f", data: { def: FORMAT, bindings: { template: "x", value1: { node: "a", optional: true } }, result: null }, nodeLabels: LABELS, entities: {} }
		})
		expect(empty.find("[data-test='pb-in-optional'] .pb-lit").text()).toBe("(empty text)")
		expect(empty.find("[data-test='pb-in-optional-more']").exists()).toBe(false)
		const plain = mount(PlaybookNode, {
			props: { id: "f", data: { def: FORMAT, bindings: { template: "x", value1: { node: "a", path: "" } }, result: null }, nodeLabels: LABELS, entities: {} }
		})
		expect(plain.find("[data-test='pb-in-optional']").exists()).toBe(false)
	})
})

describe("resultViewer: an input that read its default", () => {
	it("tags the optional input and the default used, as the server recorded them; neither on an ordinary one", async () => {
		const result = {
			node_id: "s",
			node_type: "format",
			status: "ok" as const,
			summary: "formatted",
			resolved_inputs: { value1: "A did not run", value2: "kept" },
			input_sources: {
				value1: { kind: "node", node: "a", path: "text", untrusted: false, optional: true, default_used: true },
				value2: { kind: "node", node: "b", path: "text", untrusted: false }
			}
		}
		const w = mount(ResultViewer, {
			props: { result, nodeId: "s", label: "summary_1" },
			attachTo: document.body
		})
		await flushPromises()
		const rows = w.findAll(".rv-input")
		expect(rows).toHaveLength(2)
		expect(rows[0].find("[data-test='rv-input-optional']").text()).toBe(OPTIONAL_RUN_TAG)
		expect(rows[0].find("[data-test='rv-input-default-used']").text()).toBe(DEFAULT_USED_TEXT)
		// the default the run read is the row's own value
		expect(rows[0].find(".rv-input-value").text()).toBe("A did not run")
		expect(rows[1].find("[data-test='rv-input-optional']").exists()).toBe(false)
		expect(rows[1].find("[data-test='rv-input-default-used']").exists()).toBe(false)
		expect(w.find("[data-test='rv-input-fallback']").exists()).toBe(false)
		w.unmount()
	})

	it("never reads the editable canvas: a binding made optional after the run shows no tag or default", async () => {
		const result = {
			node_id: "s",
			node_type: "format",
			status: "ok" as const,
			summary: "formatted",
			resolved_inputs: { value2: "kept" },
			input_sources: { value2: { kind: "node", node: "b", path: "text", untrusted: false } }
		}
		// ResultViewer has no bindings prop: an attribute passed anyway falls through to the root and changes nothing
		const w = mount(ResultViewer, { props: { result, nodeId: "s", label: "summary_1" }, attachTo: document.body })
		await flushPromises()
		expect(Object.keys(w.props())).not.toContain("bindings")
		expect(w.find("[data-test='rv-input-optional']").exists()).toBe(false)
		expect(w.find("[data-test='rv-input-default-used']").exists()).toBe(false)
		expect(w.text()).not.toContain("if not run")
		w.unmount()
	})
})

describe("runTimeline: which inputs read a default", () => {
	it("a live row (input_sources) and a dry row (data.defaulted_inputs) both say it; a pending row says nothing", () => {
		const live = {
			node_id: "s",
			node_type: "format",
			status: "ok" as const,
			summary: "formatted",
			started_at: "2026-11-25T10:00:01Z",
			finished_at: "2026-11-25T10:00:02Z",
			input_sources: { value2: { kind: "node", node: "b", untrusted: false, optional: true, default_used: true } }
		}
		const dry: PlaybookNodeRun = {
			node_id: "d",
			node_type: "format",
			status: "ok",
			summary: "Dry run — would execute",
			finished_at: "2026-11-25T10:00:03Z",
			data: { dry_run: true, resolved_inputs: { value2: "B did not run" }, defaulted_inputs: ["value2"] }
		}
		const pending: PlaybookNodeRun = { node_id: "p", node_type: "format", status: "pending", summary: "" }
		const w = mount(RunTimeline, { props: { nodes: [live, dry, pending] } })
		const notes = w.findAll(".rb-tl-note").map(n => n.text())
		expect(notes[0]).toContain("default used: value2")
		expect(notes[1]).toContain("default used: value2")
		expect(notes[2]).not.toContain("default used")
	})
})
