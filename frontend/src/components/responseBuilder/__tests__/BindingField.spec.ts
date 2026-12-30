/**
 * BindingField (D15): the full-width, self-explaining input editor. These tests pin the three things the
 * review flagged as untested — (1) a picker input (event source / assignee / tag) renders a select fed from
 * the run customer's pickers, event sources and tags being typeable past the list while assignees are strict;
 * (2) the customer-named empty / placeholder text; (3) a free-text value (literal) input shows the four-way
 * Source control, so a command can be routed from an upstream block (and a loaded NodeRef shows as that
 * binding, not an empty, clobber-on-edit field). Mounted over a stub builder context; no network.
 */
import type { PlaybookNodeInputDef } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { describe, expect, it, vi } from "vitest"
import { ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BindingField from "../BindingField.vue"

const ENTITY_TYPES = [
	{ key: "ip", label: "IP", placeholder: "IP address" },
	{ key: "host", label: "Host", placeholder: "hostname" }
]

/** A builder-context stub: only the binding writers BindingField reads, enough for every branch. */
function ctx(over: Record<string, unknown> = {}) {
	return {
		ENTITY_TYPES,
		entities: {},
		// the context's nodeLabels is a computed id → name map (a ref, as useBuilder provides it)
		nodeLabels: ref({ fetch_1: "fetch_one_1" }),
		bindingSelectValue: (n: any, name: string) => {
			const b = n.data.bindings[name]
			if (b && typeof b === "object" && "entity" in b) return b.entity
			if (b && typeof b === "object" && "node" in b) return `__node__:${b.node}`
			if (b && typeof b === "object" && "item" in b) return "__item__"
			return "__literal__"
		},
		bindingOptions: () => [{ key: "__nodes__", children: [{ label: "Output of fetch_1", value: "__node__:fetch_1" }] }],
		onBindSelect: vi.fn(),
		literalValue: (n: any, name: string) => (typeof n.data.bindings[name] === "string" ? n.data.bindings[name] : ""),
		setLiteral: vi.fn(),
		nodeRefPath: (n: any, name: string) => {
			const b = n.data.bindings[name]
			return b && typeof b === "object" && "path" in b ? (b.path ?? "") : ""
		},
		setNodeRefPath: vi.fn(),
		nodeRefTargetFields: () => [],
		datapathSelectValue: () => null,
		datapathOptions: () => [],
		onDatapathSelect: vi.fn(),
		itemRefPath: () => "",
		setItemRefPath: vi.fn(),
		...over
	} as Record<string, unknown>
}

function node(bindings: Record<string, unknown> = {}) {
	return { id: "blk1", data: { def: { type: "event_search", inputs: [] }, bindings, foreach: null } }
}

function render(input: PlaybookNodeInputDef, pickers: unknown, bindings: Record<string, unknown> = {}, over = {}) {
	return mount(BindingField, {
		props: { input, node: node(bindings) as any, pickers: pickers as any },
		global: { provide: { [BuilderKey]: ctx(over) } }
	})
}

const source = (name: string): PlaybookNodeInputDef => ({ name, label: name, kind: "literal", required: false, picker: "event_source" })
const assignee: PlaybookNodeInputDef = { name: "assigned_to", label: "Assign to", kind: "literal", required: false, picker: "assignee" }
const tag: PlaybookNodeInputDef = { name: "tag", label: "Tag", kind: "literal", required: false, picker: "alert_tag" }

const PICKERS = {
	event_sources: [{ name: "office365", enabled: true }, { name: "wazuh", enabled: false }],
	assignees: [{ username: "jane", role: "analyst" }],
	tags: ["malware", "phishing"],
	loading: false,
	error: "",
	customerCode: "ACME"
}

describe("bindingField pickers", () => {
	it("event_source: options are the customer's sources, typeable past the list", () => {
		const w = render(source("source_name"), PICKERS)
		const sel = w.findComponent(NSelect)
		expect(sel.props("options")).toEqual([
			{ label: "office365", value: "office365" },
			{ label: "wazuh (disabled)", value: "wazuh" }
		])
		expect(sel.props("tag")).toBe(true) // the backend documents event_source as a hint — may be typed
		expect(String(sel.props("placeholder"))).toContain("Event sources on ACME")
	})

	it("event_source: a customer-named empty state when there are no sources", () => {
		const w = render(source("source_name"), { ...PICKERS, event_sources: [] })
		expect(w.text()).toContain("No event sources for ACME yet: type one")
	})

	it("assignee: options are the SOC users, value is the username, and it is NOT typeable", () => {
		const w = render(assignee, PICKERS)
		const sel = w.findComponent(NSelect)
		expect(sel.props("options")).toEqual([{ label: "jane · analyst", value: "jane" }])
		expect(sel.props("tag")).toBe(false)
	})

	it("alert_tag: options are the tags, typeable, with a customer-named empty state", () => {
		const w = render(tag, PICKERS)
		expect(w.findComponent(NSelect).props("tag")).toBe(true)
		expect(w.findComponent(NSelect).props("options")).toEqual([
			{ label: "malware", value: "malware" },
			{ label: "phishing", value: "phishing" }
		])
		const empty = render(tag, { ...PICKERS, tags: [] })
		expect(empty.text()).toContain("No tags used on ACME's alerts yet: type one")
	})

	it("neutralises a picker label that carries a bidi / zero-width character", () => {
		const w = render(source("source_name"), { ...PICKERS, event_sources: [{ name: "evil‮exe", enabled: true }] })
		const label = (w.findComponent(NSelect).props("options") as { label: string }[])[0].label
		expect(label).not.toContain("‮")
		expect(label).toContain("U+202E")
	})
})

describe("bindingField source control", () => {
	const command: PlaybookNodeInputDef = { name: "command", label: "Command", kind: "literal", required: true }

	it("a free-text value input shows the four-way Source control", () => {
		const w = render(command, null)
		const labels = w.findAll(".rb-bf-source button").map(b => b.text())
		expect(labels).toEqual(["Run input", "Block output", "Current item", "Value"])
	})

	it("a literal already bound to a block output shows 'Block output', not an empty value field", () => {
		const w = render(command, null, { command: { node: "fetch_1", path: "" } })
		const blockOut = w.findAll(".rb-bf-source button").find(b => b.text() === "Block output")
		expect(blockOut?.attributes("aria-pressed")).toBe("true")
		// the plain value textarea is NOT what renders for a node binding (so a keystroke can't clobber it)
		expect(w.find("textarea").exists()).toBe(false)
		// the "reads" line names the bound block from the id → name map, never "missing block" (D25's cause)
		expect(w.find(".rb-bf-reads").text()).toContain("fetch_one_1")
		expect(w.find(".rb-bf-reads").text()).not.toContain("missing block")
	})

	it("a NodeRef to a block the picker no longer offers (now downstream: a loop) keeps 'Block output' enabled (D36)", () => {
		const w = render(command, null, { command: { node: "fetch_1", path: "" } }, { bindingOptions: () => [] })
		const blockOut = w.findAll(".rb-bf-source button").find(b => b.text() === "Block output")
		expect(blockOut?.attributes("aria-pressed")).toBe("true")
		expect(blockOut?.attributes("disabled")).toBeUndefined()
	})

	it("choosing 'Block output' binds the first block offered and opens its fields at once (#1473)", async () => {
		// Left at the block alone, the input read the whole block: a Format wrote {"ioc":…} into a comment.
		const { reactive } = await import("vue")
		const n = reactive(node({ command: "" })) as any
		const onBindSelect = vi.fn((nd: any, name: string, v: string) => {
			nd.data.bindings[name] = v.startsWith("__node__:") ? { node: v.slice(9), path: "" } : ""
		})
		const w = mount(BindingField, {
			props: { input: command, node: n, pickers: null as any },
			global: { provide: { [BuilderKey]: ctx({ onBindSelect }) }, stubs: { DatapathPicker: { template: "<div class='dp-stub' />" } } }
		})
		expect(w.find(".dp-stub").exists()).toBe(false)
		await w.findAll(".rb-bf-source button").find(b => b.text() === "Block output")?.trigger("click")
		expect(onBindSelect).toHaveBeenCalledWith(n, "command", "__node__:fetch_1")
		expect(w.find(".dp-stub").exists()).toBe(true)
	})

	it("with no upstream block, 'Block output' is disabled while another source is selected", () => {
		const w = render(command, null, {}, { bindingOptions: () => [] })
		const blockOut = w.findAll(".rb-bf-source button").find(b => b.text() === "Block output")
		expect(blockOut?.attributes("disabled")).toBeDefined()
	})
})

describe("bindingField: the optional binding (CF-8)", () => {
	const value1: PlaybookNodeInputDef = { name: "value1", label: "Value 1", kind: "entity", required: false, optional_allowed: true }

	it("renders the Optional control only for a block-output binding of an input that allows it", () => {
		const ref = { node: "fetch_1", path: "text" }
		expect(render(value1, null, { value1: ref }).find("[data-test='optional-binding']").exists()).toBe(true)
		expect(render({ ...value1, optional_allowed: false }, null, { value1: ref }).find("[data-test='optional-binding']").exists()).toBe(false)
		expect(render(value1, null, { value1: { entity: "ip" } }).find("[data-test='optional-binding']").exists()).toBe(false)
		expect(render(value1, null, { value1: "literal" }).find("[data-test='optional-binding']").exists()).toBe(false)
	})

	it("the reads line names an optional binding's default, whole", () => {
		const long = "x".repeat(700)
		const reads = render(value1, null, { value1: { node: "fetch_1", path: "text", optional: true, default: long } }).find(".rb-bf-reads").text()
		expect(reads).toContain("← fetch_one_1:text · if not run: ")
		expect(reads).not.toContain("optional")
		expect(reads.replace(/\s+/g, "")).toContain(long)
		const empty = render(value1, null, { value1: { node: "fetch_1", path: "text", optional: true } }).find(".rb-bf-reads").text()
		expect(empty).toContain("if not run: (empty text)")
		expect(render(value1, null, { value1: { node: "fetch_1", path: "text" } }).find(".rb-bf-reads").text()).not.toContain("optional")
	})
})
