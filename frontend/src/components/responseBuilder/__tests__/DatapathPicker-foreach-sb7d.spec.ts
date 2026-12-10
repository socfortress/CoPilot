/**
 * SB-7D: the datapath picker's for-each affordances on Shuffle blocks. A Shuffle write block (the server refuses it in
 * a for-each) is offered no "Run once per item" and no "Current item" source, even with a loop set before; a Shuffle
 * read block is offered "Run once per item" and, once it loops, the "Current item" source.
 */
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DatapathPicker from "../DatapathPicker.vue"
import { SHUFFLE_FOREACH_NOTE } from "../shuffleForeach"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

function block(id: string, type: string, risk: "read" | "write" | "change", over: { foreach?: { node: string; path?: string } | null; result?: unknown } = {}): FlowNode {
	return {
		id,
		type: "playbook",
		position: { x: 0, y: 0 },
		data: {
			def: { type, label: type, category: "logic", description: "", inputs: [], required_scopes: [], output_kind: "result", risk, outputs: [] },
			bindings: {},
			params: {},
			foreach: over.foreach ?? null,
			result: over.result ?? null
		}
	}
}

const ES = block("es", "event_search", "read", { result: { status: "ok", summary: "", data: { events: [{ ip: "1.1.1.1" }], total: 1 } } })
const WRITE = block("sw", "shuffle_action_write", "write")
const WRITE_LOOP = block("swl", "shuffle_action_write", "write", { foreach: { node: "es", path: "events" } })
const READ = block("sr", "shuffle_action_read", "read")
const READ_LOOP = block("srl", "shuffle_action_read", "read", { foreach: { node: "es", path: "events" } })

function ctx() {
	return {
		nodes: ref([ES, WRITE, WRITE_LOOP, READ, READ_LOOP]),
		edges: ref([]),
		nodeLabels: ref({ es: "event_search_1", sw: "shuffle_write_1", swl: "shuffle_write_2", sr: "shuffle_read_1", srl: "shuffle_read_2" }),
		entities: reactive({ ip: "" }),
		ENTITY_TYPES: [{ key: "ip", label: "IP", placeholder: "IP address" }],
		onBindSelect: vi.fn(),
		setNodeRefPath: vi.fn(),
		setItemRefPath: vi.fn(),
		setForeachNode: vi.fn(),
		setForeachPath: vi.fn()
	}
}

/** The server's for-each wrapper (node-types foreach_outputs), as much of it as these tests read. */
const FOREACH = [
	{ path: "count", type: "number" },
	{ path: "results", type: "list", item_fields: ["status", "summary", "error"] },
	{ path: "runs", type: "list", item_fields: ["index", "item", "status"] },
	{ path: "not_sent", type: "number" },
	{ path: "item_cap", type: "object" },
	{ path: "item_cap.note", type: "string" }
]

const INPUT = { name: "value", label: "Value", kind: "literal" as const, required: false }

function render(node: FlowNode) {
	return mount(DatapathPicker, { props: { node, input: INPUT, mode: "input" }, global: { provide: { [BuilderKey]: ctx() } } })
}

async function eventsLeafActions(w: ReturnType<typeof render>): Promise<string[]> {
	const row = w.findAll("button.rb-dp-row").find(b => b.text().includes("event_search_1"))
	if (!row) throw new Error("no event_search_1 row")
	await row.trigger("click")
	const leaf = w.findAll(".rb-dp-leaf").find(l => l.text().includes("event_search_1:events"))
	if (!leaf) throw new Error("no events leaf")
	return leaf.findAll("button.rb-dp-act").map(b => b.text())
}

beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
afterEach(() => vi.unstubAllGlobals())

describe("datapathPicker — for-each on Shuffle blocks (SB-7D)", () => {
	it("offers a Shuffle write block no 'Run once per item'", async () => {
		const actions = await eventsLeafActions(render(WRITE))
		expect(actions.some(t => t.includes("Use whole list"))).toBe(true)
		expect(actions.some(t => t.includes("Run once per item"))).toBe(false)
	})

	it("hides the 'Current item' source for a Shuffle write block even with a loop set", () => {
		expect(render(WRITE_LOOP).text()).not.toContain("Current item")
	})

	it("offers a Shuffle read block 'Run once per item'", async () => {
		const actions = await eventsLeafActions(render(READ))
		expect(actions.some(t => t.includes("Run once per item"))).toBe(true)
	})

	it("lists the 'Current item' source for a looping Shuffle read block", () => {
		expect(render(READ_LOOP).text()).toContain("Current item")
	})
})

describe("datapathPicker — the bounded loop and a for-each block's outputs (SB-7D review)", () => {
	it("says a Shuffle read block's loop is bounded where it offers 'Run once per item'", async () => {
		const w = render(READ)
		await eventsLeafActions(w)
		expect(w.find("[data-test=foreach-note]").text()).toContain(SHUFFLE_FOREACH_NOTE)
	})

	it("says nothing of it for a Shuffle write block", async () => {
		const w = render(WRITE)
		await eventsLeafActions(w)
		expect(w.find("[data-test=foreach-note]").exists()).toBe(false)
	})

	it("offers a looping Shuffle read block's for-each wrapper before it has run, runs and item_cap included", async () => {
		const looped = block("lr", "shuffle_action_read", "read", { foreach: { node: "es", path: "events" } })
		const other = block("lo", "event_search", "read", { foreach: { node: "es", path: "events" } })
		const c = {
			...ctx(),
			nodes: ref([ES, looped, other, WRITE]),
			nodeLabels: ref({ es: "event_search_1", lr: "shuffle_read_9", lo: "event_search_9", sw: "shuffle_write_1" }),
			cat: { foreachOutputs: ref(FOREACH) }
		}
		const w = mount(DatapathPicker, { props: { node: WRITE, input: INPUT, mode: "input" }, global: { provide: { [BuilderKey]: c } } })
		const pick = async (label: string) => {
			const row = w.findAll("button.rb-dp-row").find(b => b.text().includes(label))
			if (!row) throw new Error(`no ${label} row`)
			await row.trigger("click")
			return w.findAll(".rb-dp-leaf .rb-dp-leaf-path").map(p => p.text())
		}
		const shufflePaths = await pick("shuffle_read_9")
		expect(shufflePaths).toEqual(expect.arrayContaining(["shuffle_read_9:count", "shuffle_read_9:runs", "shuffle_read_9:item_cap.note"]))
		await w.find(".rb-dp-back").trigger("click")
		const otherPaths = await pick("event_search_9")
		expect(otherPaths).toEqual(expect.arrayContaining(["event_search_9:count", "event_search_9:results"]))
		expect(otherPaths.some(p => p.includes(":runs") || p.includes(":item_cap") || p.includes(":not_sent"))).toBe(false)
	})
})

describe("datapathPicker — the logic blocks never loop (RB-2D)", () => {
	it("offers a Decision, Prompt, Join or Sub-playbook block no 'Run once per item'", async () => {
		for (const type of ["decision", "prompt", "join", "subplaybook"]) {
			const w = mount(DatapathPicker, {
				props: { node: block(`l-${type}`, type, "read"), input: INPUT, mode: "input" },
				global: { provide: { [BuilderKey]: ctx() } }
			})
			const actions = await eventsLeafActions(w)
			expect([type, actions.some(t => t.includes("Use whole list"))]).toEqual([type, true])
			expect([type, actions.some(t => t.includes("Run once per item"))]).toEqual([type, false])
			w.unmount()
		}
	})

	it("hides the 'Current item' source for a looped Decision (a saved playbook's loop)", () => {
		expect(render(block("dl", "decision", "read", { foreach: { node: "es", path: "events" } })).text()).not.toContain("Current item")
	})
})
