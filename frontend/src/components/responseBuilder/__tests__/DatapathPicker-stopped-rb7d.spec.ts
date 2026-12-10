/**
 * RB-7D: the datapath picker offers a looping non-Shuffle block's `stopped` fields (the server sets them only when the
 * loop isn't bounded) with the server's descriptions, and never on a Shuffle or datastore loop, which keep their own
 * runs, not_sent and item_cap.
 */
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DatapathPicker from "../DatapathPicker.vue"
import { blockDeclaredOutputs, wrapperDescription } from "../datapaths"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

function block(id: string, type: string, risk: "read" | "write" | "change", foreach: { node: string; path?: string } | null = null): FlowNode {
	return {
		id,
		type: "playbook",
		position: { x: 0, y: 0 },
		data: {
			def: { type, label: type, category: "logic", description: "", inputs: [], required_scopes: [], output_kind: "result", risk, outputs: [] },
			bindings: {},
			params: {},
			foreach,
			result: null
		}
	}
}

/** The server's for-each wrapper (node-types foreach_outputs), with its descriptions (backend outputs.py). */
const FOREACH = [
	{ path: "count", type: "number" as const, description: "How many items the block ran for." },
	{ path: "results", type: "list" as const, item_fields: ["status", "summary", "error"], description: "Each run's outcome, in list order." },
	{ path: "runs", type: "list" as const, item_fields: ["index", "item", "status"], description: "Shuffle blocks only: one row per item in list order." },
	{ path: "not_sent", type: "number" as const, description: "Shuffle blocks only: how many items were never sent to Shuffle." },
	{ path: "item_cap", type: "object" as const, description: "Shuffle blocks only: present when the list was longer than a Shuffle block runs over, and so was cut." },
	{ path: "item_cap.note", type: "string" as const, description: "Shuffle blocks only: why the list was cut." },
	{
		path: "stopped",
		type: "object" as const,
		description:
			"Not on Shuffle blocks (they say it in runs and not_sent): present when an item's answer would have been every later item's too (the service is limiting CoPilot's requests or is not configured in CoPilot), so the block stopped there with items left."
	},
	{ path: "stopped.kind", type: "string" as const, description: "Not on Shuffle blocks: why the block stopped, rate_limited or not_configured." },
	{ path: "stopped.reason", type: "string" as const, description: "Not on Shuffle blocks: the fixed text of the answer that stopped the block." },
	{ path: "stopped.items_left", type: "number" as const, description: "Not on Shuffle blocks: how many items were never run after the block stopped." }
]

const ES = block("es", "event_search", "read")
const VT_LOOP = block("vt", "virustotal_ioc", "read", { node: "es", path: "events" })
const SR_LOOP = block("sr", "shuffle_action_read", "read", { node: "es", path: "events" })
const DR_LOOP = block("dr", "shuffle_datastore_read", "read", { node: "es", path: "events" })
const DW_LOOP = block("dw", "shuffle_datastore_write", "write", { node: "es", path: "events" })
const TARGET = block("t", "format", "read")

const INPUT = { name: "value", label: "Value", kind: "literal" as const, required: false }

function render() {
	const c = {
		nodes: ref([ES, VT_LOOP, SR_LOOP, DR_LOOP, DW_LOOP, TARGET]),
		edges: ref([]),
		nodeLabels: ref({ es: "event_search_1", vt: "virustotal_1", sr: "shuffle_read_1", dr: "datastore_read_1", dw: "datastore_write_1", t: "format_1" }),
		entities: reactive({ ip: "" }),
		ENTITY_TYPES: [{ key: "ip", label: "IP", placeholder: "IP address" }],
		onBindSelect: vi.fn(),
		setNodeRefPath: vi.fn(),
		setItemRefPath: vi.fn(),
		setForeachNode: vi.fn(),
		setForeachPath: vi.fn(),
		cat: { foreachOutputs: ref(FOREACH) }
	}
	return mount(DatapathPicker, { props: { node: TARGET, input: INPUT, mode: "input" }, global: { provide: { [BuilderKey]: c } } })
}

async function pick(w: ReturnType<typeof render>, label: string) {
	const back = w.find(".rb-dp-back")
	if (back.exists()) await back.trigger("click")
	const row = w.findAll("button.rb-dp-row").find(b => b.text().includes(label))
	if (!row) throw new Error(`no ${label} row`)
	await row.trigger("click")
	return w.findAll(".rb-dp-leaf").map(l => ({ path: l.find(".rb-dp-leaf-path").text(), desc: l.find("[data-test=dp-leaf-desc]").exists() ? l.find("[data-test=dp-leaf-desc]").text() : null }))
}

beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
afterEach(() => vi.unstubAllGlobals())

describe("datapathPicker — a stopped loop's fields (RB-7D)", () => {
	it("offers a looping VirusTotal block's stopped fields with the server's descriptions, and no Shuffle-only field", async () => {
		const leaves = await pick(render(), "virustotal_1")
		const paths = leaves.map(l => l.path)
		expect(paths).toEqual(expect.arrayContaining(["virustotal_1:stopped", "virustotal_1:stopped.kind", "virustotal_1:stopped.reason", "virustotal_1:stopped.items_left"]))
		for (const p of ["runs", "not_sent", "item_cap", "item_cap.note"]) expect(paths).not.toContain(`virustotal_1:${p}`)
		const desc = (p: string) => leaves.find(l => l.path === `virustotal_1:${p}`)?.desc
		expect(desc("stopped")).toBe(
			"Present when an item's answer would have been every later item's too (the service is limiting CoPilot's requests or is not configured in CoPilot), so the block stopped there with items left."
		)
		expect(desc("stopped.kind")).toBe("Why the block stopped, rate_limited or not_configured.")
		expect(desc("stopped.items_left")).toBe("How many items were never run after the block stopped.")
		expect(desc("count")).toBe("How many items the block ran for.")
	})

	it("offers a looping Shuffle read and a datastore read or write no stopped field", async () => {
		const w = render()
		for (const label of ["shuffle_read_1", "datastore_read_1", "datastore_write_1"]) {
			const paths = (await pick(w, label)).map(l => l.path)
			expect(paths.some(p => p.startsWith(`${label}:stopped`)), label).toBe(false)
			expect(paths, label).toContain(`${label}:runs`)
		}
		const shuffle = await pick(w, "shuffle_read_1")
		expect(shuffle.find(l => l.path === "shuffle_read_1:not_sent")?.desc).toBe("How many items were never sent to Shuffle.")
	})
})

describe("rB-7D blockDeclaredOutputs and wrapperDescription", () => {
	it("filters by the block's loop and keeps each description", () => {
		const vt = blockDeclaredOutputs({ type: "virustotal_ioc", outputs: [] }, { node: "es" }, FOREACH)
		expect(vt.map(l => l.path)).toEqual(["count", "results", "stopped", "stopped.kind", "stopped.reason", "stopped.items_left"])
		expect(vt[0]).toEqual({ path: "count", type: "number", contains: undefined, itemFields: undefined, description: "How many items the block ran for." })
		const sr = blockDeclaredOutputs({ type: "shuffle_action_read", outputs: [] }, { node: "es" }, FOREACH)
		expect(sr.map(l => l.path)).toEqual(["count", "results", "runs", "not_sent", "item_cap", "item_cap.note"])
		// without a loop, the block's own outputs
		expect(blockDeclaredOutputs({ type: "virustotal_ioc", outputs: [] }, null, FOREACH)).toEqual([])
	})

	it("leaves no description key when the server sent none", () => {
		const out = blockDeclaredOutputs({ type: "virustotal_ioc", outputs: [] }, { node: "es" }, [{ path: "count", type: "number" }])
		expect(out).toEqual([{ path: "count", type: "number", contains: undefined, itemFields: undefined }])
	})

	it("strips only the leading scope qualifier and capitalises", () => {
		expect(wrapperDescription("Shuffle blocks only: how many items were never sent to Shuffle.")).toBe("How many items were never sent to Shuffle.")
		expect(wrapperDescription("Not on Shuffle blocks (they say it in runs and not_sent): present when x.")).toBe("Present when x.")
		expect(wrapperDescription("Not on Shuffle blocks: why.")).toBe("Why.")
		expect(wrapperDescription("How many items the block ran for.")).toBe("How many items the block ran for.")
		expect(wrapperDescription("plain text, Shuffle blocks only: kept")).toBe("Plain text, Shuffle blocks only: kept")
		expect(wrapperDescription(undefined)).toBe("")
		expect(wrapperDescription(3)).toBe("")
		expect(wrapperDescription("")).toBe("")
	})
})
