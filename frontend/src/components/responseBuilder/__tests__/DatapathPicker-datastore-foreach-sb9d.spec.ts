/**
 * SB-9D: the datapath picker's for-each affordances on the Shuffle datastore blocks. A Read listing its category (the
 * server refuses it in a for-each) is offered no "Run once per item" and no "Current item" source, even with a loop set
 * before; a Read of one key and a Write are offered "Run once per item" with the datastore loop's note; a Delete (a
 * change, which never loops) is offered neither.
 */
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DatapathPicker from "../DatapathPicker.vue"
import { DATASTORE_FOREACH_READ_NOTE, DATASTORE_FOREACH_WRITE_NOTE } from "../shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

function block(
	id: string,
	type: string,
	risk: "read" | "write" | "change",
	over: { foreach?: { node: string; path?: string } | null; result?: unknown; bindings?: Record<string, string> } = {}
): FlowNode {
	return {
		id,
		type: "playbook",
		position: { x: 0, y: 0 },
		data: {
			def: { type, label: type, category: "logic", description: "", inputs: [], required_scopes: [], output_kind: "result", risk, outputs: [] },
			bindings: over.bindings ?? {},
			params: {},
			foreach: over.foreach ?? null,
			result: over.result ?? null
		}
	}
}

const LOOP = { node: "es", path: "events" }
const ES = block("es", "event_search", "read", { result: { status: "ok", summary: "", data: { events: [{ ip: "1.1.1.1" }], total: 1 } } })
const READ_KEY = block("rk", "shuffle_datastore_read", "read", { bindings: { mode: "key" } })
const READ_KEY_LOOP = block("rkl", "shuffle_datastore_read", "read", { bindings: { mode: "key" }, foreach: LOOP })
const READ_LIST = block("rl", "shuffle_datastore_read", "read", { bindings: { mode: "list" } })
const READ_LIST_LOOP = block("rll", "shuffle_datastore_read", "read", { bindings: { mode: "list" }, foreach: LOOP })
const WRITE = block("dw", "shuffle_datastore_write", "write")
const DELETE = block("dd", "shuffle_datastore_delete", "change")

function ctx() {
	return {
		nodes: ref([ES, READ_KEY, READ_KEY_LOOP, READ_LIST, READ_LIST_LOOP, WRITE, DELETE]),
		edges: ref([]),
		nodeLabels: ref({ es: "event_search_1", rk: "ds_read_1", rkl: "ds_read_2", rl: "ds_read_3", rll: "ds_read_4", dw: "ds_write_1", dd: "ds_delete_1" }),
		entities: reactive({ ip: "" }),
		ENTITY_TYPES: [{ key: "ip", label: "IP", placeholder: "IP address" }],
		onBindSelect: vi.fn(),
		setNodeRefPath: vi.fn(),
		setItemRefPath: vi.fn(),
		setForeachNode: vi.fn(),
		setForeachPath: vi.fn()
	}
}

// not one of the inputs that pick the entry, so an untrusted source stays pickable and the list leaf is reachable
const INPUT = { name: "note", label: "Note", kind: "literal" as const, required: false }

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

describe("datapathPicker — for-each on the Shuffle datastore blocks (SB-9D)", () => {
	it("offers a Read listing its category no 'Run once per item' and no loop note", async () => {
		const w = render(READ_LIST)
		const actions = await eventsLeafActions(w)
		expect(actions.some(t => t.includes("Use whole list"))).toBe(true)
		expect(actions.some(t => t.includes("Run once per item"))).toBe(false)
		expect(w.find("[data-test=foreach-note]").exists()).toBe(false)
	})

	it("hides the 'Current item' source for a Read listing its category even with a loop set", () => {
		expect(render(READ_LIST_LOOP).text()).not.toContain("Current item")
	})

	it("offers a Read of one key 'Run once per item' with the datastore read note", async () => {
		const w = render(READ_KEY)
		const actions = await eventsLeafActions(w)
		expect(actions.some(t => t.includes("Run once per item"))).toBe(true)
		expect(w.find("[data-test=foreach-note]").text()).toContain(DATASTORE_FOREACH_READ_NOTE)
	})

	it("lists the 'Current item' source for a looping Read of one key", () => {
		expect(render(READ_KEY_LOOP).text()).toContain("Current item")
	})

	it("offers a Write 'Run once per item' with the datastore write note", async () => {
		const w = render(WRITE)
		const actions = await eventsLeafActions(w)
		expect(actions.some(t => t.includes("Run once per item"))).toBe(true)
		expect(w.find("[data-test=foreach-note]").text()).toContain(DATASTORE_FOREACH_WRITE_NOTE)
	})

	it("offers a Delete no loop at all (it needs approval, so it never loops)", async () => {
		const w = render(DELETE)
		const actions = await eventsLeafActions(w)
		expect(actions.some(t => t.includes("Run once per item"))).toBe(false)
		expect(w.find("[data-test=foreach-note]").exists()).toBe(false)
	})
})
