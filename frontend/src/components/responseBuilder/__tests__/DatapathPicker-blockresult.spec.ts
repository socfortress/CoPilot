/**
 * CF-7: the datapath picker's "Block result" group. After a block's own fields it lists the server's
 * `block_outputs` (block_status, block_error), for a for-each block too, read whole: "Use this field" binds
 * {node, path: "block_status"}. Never in for-each mode (a list is never one of them), never for a Sub-playbook block,
 * never twice when the last run's data happens to carry a key of that name, and a value is shown as text.
 */
import type { PlaybookOutputField } from "@/types/playbooks.d"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DatapathPicker from "../DatapathPicker.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const BLOCK_OUTPUTS: PlaybookOutputField[] = [
	{ path: "block_status", type: "string", description: "How the block ended" },
	{ path: "block_error", type: "string", contains: ["text"] }
]

function block(
	id: string,
	type: string,
	over: { outputs?: PlaybookOutputField[]; result?: unknown; foreach?: { node: string; path?: string } | null } = {}
): FlowNode {
	return {
		id,
		type: "playbook",
		position: { x: 0, y: 0 },
		data: {
			def: { type, label: type, category: "logic", description: "", inputs: [], required_scopes: [], output_kind: "result", outputs: over.outputs ?? [] },
			bindings: {},
			params: {},
			foreach: over.foreach ?? null,
			result: over.result ?? null
		}
	}
}

const READER = block("reader", "format")
const VT = block("vt", "virustotal_ip", {
	outputs: [{ path: "malicious", type: "number" }],
	result: { status: "error", error: "<b>VirusTotal</b> timed out", data: { block_status: "decoy" } }
})
const LOOP = block("loop", "format", { foreach: { node: "vt", path: "items" }, outputs: [{ path: "items", type: "list" }] })
const SUB = block("sub", "subplaybook", { outputs: [{ path: "output", type: "object" }] })
const ES = block("es", "event_search", { outputs: [{ path: "events", type: "list", item_fields: ["ip"] }] })

let writers: Record<string, ReturnType<typeof vi.fn>>

function ctx(blockOutputs: PlaybookOutputField[] | null = BLOCK_OUTPUTS) {
	writers = { onBindSelect: vi.fn(), setNodeRefPath: vi.fn(), setItemRefPath: vi.fn(), setForeachNode: vi.fn(), setForeachPath: vi.fn() }
	return {
		nodes: ref([READER, VT, LOOP, SUB, ES]),
		edges: ref([]),
		nodeLabels: ref({ reader: "format_1", vt: "virustotal_1", loop: "format_loop_1", sub: "enrich_1", es: "events_1" }),
		entities: reactive({ ip: "" }),
		ENTITY_TYPES: [{ key: "ip", label: "IP", placeholder: "IP address" }],
		cat: blockOutputs ? { blockOutputs: computed(() => blockOutputs), blockTrustedPaths: computed(() => ["block_status"]) } : {},
		...writers
	}
}

const INPUT = { name: "value1", label: "Value 1", kind: "literal" as const, required: false }

function render(props: Record<string, unknown> = {}, blockOutputs: PlaybookOutputField[] | null = BLOCK_OUTPUTS) {
	return mount(DatapathPicker, {
		props: { node: READER, input: INPUT, mode: "input", ...props },
		global: { provide: { [BuilderKey]: ctx(blockOutputs) } }
	})
}

async function descendInto(w: ReturnType<typeof render>, label: string) {
	const row = w.findAll("button.rb-dp-row").find(b => b.text().includes(label))
	if (!row) throw new Error(`no source row for ${label}`)
	await row.trigger("click")
}

const metaRows = (w: ReturnType<typeof render>) => w.findAll("[data-test='dp-block-result']")

beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
afterEach(() => vi.unstubAllGlobals())

describe("datapathPicker: the Block result group (CF-7)", () => {
	it("lists block_status and block_error after the block's own fields, with what the last run read", async () => {
		const w = render()
		await descendInto(w, "virustotal_1")
		const groups = w.findAll(".rb-dp-group").map(g => g.text())
		expect(groups).toContain("Block result")
		const rows = metaRows(w)
		expect(rows.map(r => r.find(".rb-dp-leaf-path").text())).toEqual(["virustotal_1:block_status", "virustotal_1:block_error"])
		// the block's own field comes first
		const order = w.findAll(".rb-dp-leaf-path").map(p => p.text())
		expect(order).toEqual(["virustotal_1:malicious", "virustotal_1:block_status", "virustotal_1:block_error"])
		expect(rows[0].find(".rb-dp-val").text()).toContain("failed")
		// an untrusted error text is shown as text, never as markup
		expect(rows[1].find(".rb-dp-val").text()).toContain("<b>VirusTotal</b> timed out")
		expect(rows[1].find(".rb-dp-val b").exists()).toBe(false)
	})

	it("'Use this field' binds {node, path: 'block_status'}", async () => {
		const w = render()
		await descendInto(w, "virustotal_1")
		await metaRows(w)[0].find("button.rb-dp-act").trigger("click")
		expect(writers.onBindSelect).toHaveBeenCalledWith(READER, "value1", "__node__:vt")
		expect(writers.setNodeRefPath).toHaveBeenCalledWith(READER, "value1", "block_status")
	})

	it("a last-run key named block_status is not listed twice", async () => {
		const w = render()
		await descendInto(w, "virustotal_1")
		const paths = w.findAll(".rb-dp-leaf-path").map(p => p.text())
		expect(paths.filter(p => p === "virustotal_1:block_status")).toHaveLength(1)
	})

	it("is shown for a for-each block too", async () => {
		const w = render()
		await descendInto(w, "format_loop_1")
		expect(metaRows(w)).toHaveLength(2)
	})

	it("is never shown for a Sub-playbook block, in for-each mode, or without the server's list", async () => {
		const sub = render()
		await descendInto(sub, "enrich_1")
		expect(metaRows(sub)).toHaveLength(0)

		const loop = render({ mode: "foreach", input: null })
		await descendInto(loop, "events_1")
		expect(metaRows(loop)).toHaveLength(0)
		expect(loop.text()).not.toContain("Block result")

		const old = render({}, null)
		await descendInto(old, "virustotal_1")
		expect(metaRows(old)).toHaveLength(0)
	})
})

describe("datapathPicker: the optional binding (CF-8)", () => {
	const OPT_INPUT = { ...INPUT, optional_allowed: true }
	function bound(bindings: FlowNode["data"]["bindings"]): FlowNode {
		const b = block("reader", "format")
		b.data.bindings = bindings
		return b
	}

	it("reopened on the bound block, shows the Optional switch under 'If the block didn't run'", async () => {
		const w = render({ node: bound({ value1: { node: "vt", path: "malicious" } }), input: OPT_INPUT })
		await nextTick()
		const section = w.find("[data-test='dp-optional']")
		expect(section.exists()).toBe(true)
		expect(section.text()).toContain("If the block didn't run")
		expect(section.find("[data-test='optional-binding']").exists()).toBe(true)
	})

	it("is not shown on another block than the bound one, without optional_allowed, or in for-each mode", async () => {
		const w = render({ node: bound({ value1: { node: "vt", path: "malicious" } }), input: OPT_INPUT })
		await nextTick()
		expect(w.find("[data-test='dp-optional']").exists()).toBe(true)
		await w.find("button.rb-dp-back").trigger("click")
		await descendInto(w, "events_1")
		expect(w.find("[data-test='dp-optional']").exists()).toBe(false)
		const plain = render({ node: bound({ value1: { node: "vt", path: "malicious" } }) })
		await nextTick()
		expect(plain.find("[data-test='optional-binding']").exists()).toBe(false)
		const fe = render({ node: bound({ value1: { node: "vt", path: "malicious" } }), input: OPT_INPUT, mode: "foreach" })
		await descendInto(fe, "format_loop_1")
		expect(fe.find("[data-test='dp-optional']").exists()).toBe(false)
	})
})
