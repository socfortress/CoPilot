/**
 * RB-11 in BindingField: a picker never reads as a silent empty select. Without the run's customer every picker (the
 * assignee too) says to pick it first; a list the server couldn't read says so with a Retry that asks again (never
 * "No event sources ... yet"); a list cut at the server's cap says it shows the first ones. All text, never HTML.
 */
import type { Pickers } from "../pickerNotes"
import type { PlaybookNodeInputDef } from "@/types/playbooks.d"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { describe, expect, it, vi } from "vitest"
import { h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BindingField from "../BindingField.vue"

function ctx() {
	return {
		ENTITY_TYPES: [{ key: "ip", label: "IP", placeholder: "IP address" }],
		entities: {},
		nodeLabels: ref({}),
		bindingSelectValue: () => "__literal__",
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
		itemRefPath: () => "",
		setItemRefPath: vi.fn()
	} as Record<string, unknown>
}

const node: FlowNode = {
	id: "blk1",
	type: "playbook",
	position: { x: 0, y: 0 },
	data: {
		def: { type: "assign_alert", label: "Assign", category: "response", description: "", inputs: [], required_scopes: [], output_kind: "result", risk: "change", outputs: [] },
		bindings: {},
		params: {},
		foreach: null,
		result: null
	}
}
const assignee: PlaybookNodeInputDef = { name: "assigned_to", label: "Assign to", kind: "literal", required: false, picker: "assignee" }
const source: PlaybookNodeInputDef = { name: "source_name", label: "Source", kind: "literal", required: false, picker: "event_source" }
const tag: PlaybookNodeInputDef = { name: "tag", label: "Tag", kind: "literal", required: false, picker: "alert_tag" }

function pickers(over: Partial<Pickers> = {}): Pickers {
	return {
		event_sources: [{ name: "office365", enabled: true }],
		assignees: [{ username: "jane", role: "analyst" }],
		tags: ["malware", "phishing"],
		truncated: [],
		unavailable: [],
		loading: false,
		error: "",
		customerCode: "ACME",
		...over
	}
}

function render(input: PlaybookNodeInputDef, p: Pickers) {
	return mount(BindingField, {
		props: { input, node, pickers: p },
		global: { provide: { [BuilderKey]: ctx() } }
	})
}

describe("bindingField pickers (RB-11)", () => {
	it("an assignee picker without a customer asks for the run's customer, never a silent empty select", () => {
		const w = render(assignee, pickers({ customerCode: "", assignees: [], event_sources: [], tags: [] }))
		const sel = w.findComponent(NSelect)
		expect(String(sel.props("placeholder"))).toBe("Pick the run's customer first")
		const note = w.find("[data-test=bf-picker-note]")
		expect(note.exists()).toBe(true)
		expect(note.text()).toContain("Pick the run's customer first to list its analysts")
		expect(w.find("[data-test=bf-picker-retry]").exists()).toBe(false)
	})

	it("an unavailable event source list says it couldn't be loaded, and Retry asks once", async () => {
		const reload = vi.fn()
		const w = render(source, pickers({ event_sources: [], unavailable: ["event_sources"], error: "<b>timed out</b>", reload }))
		const note = w.find("[data-test=bf-picker-note]")
		expect(note.classes()).toContain("rb-bf-warn")
		expect(note.text()).toContain("Couldn't load the event sources for ACME")
		expect(w.text()).not.toContain("No event sources")
		// the server's text is shown as text, never as HTML
		expect(note.text()).toContain("<b>timed out</b>")
		expect(note.find("b").exists()).toBe(false)
		await w.find("[data-test=bf-picker-retry]").trigger("click")
		expect(reload).toHaveBeenCalledTimes(1)
	})

	it("a truncated tag list says it shows the most used ones", () => {
		const w = render(tag, pickers({ truncated: ["tags"] }))
		expect(w.find("[data-test=bf-picker-note]").text()).toContain("Showing the 2 most used tags on ACME's alerts")
	})

	it("a whole list with nothing cut says nothing more", () => {
		const w = render(source, pickers())
		expect(w.find("[data-test=bf-picker-note]").exists()).toBe(false)
		expect(String(w.findComponent(NSelect).props("placeholder"))).toBe("Event sources on ACME, or type one")
	})

	it("an assignee list that couldn't be loaded says so in the box too", () => {
		const w = render(assignee, pickers({ assignees: [], unavailable: ["assignees"] }))
		expect(String(w.findComponent(NSelect).props("placeholder"))).toBe("Couldn't load the analysts")
		expect(w.find("[data-test=bf-picker-note]").text()).toBe("Couldn't load the analysts for ACME")
	})
})

describe("bindingField pickers: the open menu (RB-11 review)", () => {
	function emptyText(w: ReturnType<typeof render>): string {
		const slot = w.findComponent(NSelect).vm.$slots.empty
		expect(slot).toBeTruthy()
		const holder = mount({ render: () => h("div", slot?.()) })
		return holder.text()
	}

	it("a typed filter matching none of the listed analysts says no match, never 'Nothing to pick'", () => {
		expect(emptyText(render(assignee, pickers()))).toBe("No analyst matches")
		expect(emptyText(render(source, pickers()))).toBe("No match")
	})

	it("an empty menu says why: no customer yet, or the list couldn't be loaded", () => {
		expect(emptyText(render(assignee, pickers({ customerCode: "", assignees: [] })))).toContain("Pick the run's customer first")
		expect(emptyText(render(assignee, pickers({ assignees: [], unavailable: ["assignees"] })))).toBe("Couldn't load the analysts for ACME")
		expect(emptyText(render(assignee, pickers({ assignees: [] })))).toBe("No analyst, responder or admin can see ACME")
	})
})

describe("bindingField pickers: the chosen value wraps (RB-32)", () => {
	it("a picked event source wraps in its trigger (rb-wrap-trigger), never cut with an ellipsis", () => {
		const w = render(source, pickers())
		expect(w.findComponent(NSelect).classes()).toContain("rb-wrap-trigger")
	})
})
