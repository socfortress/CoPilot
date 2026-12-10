/**
 * PB-11 pure rules and the datapath picker's path grammar:
 * - deleteKeyTargets: Delete and Backspace remove the selected blocks, only Backspace the selected connections;
 * - connectionRefusal refuses an edge closing a data cycle, worded as the consequence with the server's term (the flow
 *   loop's text still wins);
 * - a paste that drops a dangling for-each also clears the block's "current item" bindings, and names them;
 * - a last-run key outside the path grammar (a space, "@", ":", a bracket, a ".") is flagged, never picked, and the
 *   custom path refuses a path the server would refuse.
 */
import type { Clipboard } from "../paste"
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookNodeInputDef, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DatapathPicker from "../DatapathPicker.vue"
import { CUSTOM_PATH_GRAMMAR_NOTE, discoverPaths, UNADDRESSABLE_NOTE } from "../datapaths"
import { connectionRefusal, DATA_CYCLE_DRAW_TEXT, isValidConnection } from "../edgeRouting"
import { deleteKeyTargets } from "../graphView"
import { remapClipboard } from "../paste"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

describe("deleteKeyTargets (PB-11)", () => {
	it("backspace removes blocks and connections, Delete only blocks, any other key nothing", () => {
		expect(deleteKeyTargets("Backspace", ["a"], ["e1"])).toEqual({ blocks: ["a"], edges: ["e1"] })
		expect(deleteKeyTargets("Backspace", [], ["e1"])).toEqual({ blocks: [], edges: ["e1"] })
		expect(deleteKeyTargets("Delete", ["a"], ["e1"])).toEqual({ blocks: ["a"], edges: [] })
		expect(deleteKeyTargets("Delete", [], ["e1"])).toEqual({ blocks: [], edges: [] })
		expect(deleteKeyTargets("x", ["a"], ["e1"])).toEqual({ blocks: [], edges: [] })
	})
})

describe("connectionRefusal and data dependencies (PB-11)", () => {
	const aFeedsB = (from: string, to: string) => from === "a" && to === "b"
	it("refuses an edge b -> a when b already reads a's output, saying what it would make and why", () => {
		expect(connectionRefusal("b", "a", [], aFeedsB)).toBe(DATA_CYCLE_DRAW_TEXT)
		expect(DATA_CYCLE_DRAW_TEXT.startsWith("That would make a circular chain of block references")).toBe(true)
		expect(isValidConnection("b", "a", [], aFeedsB)).toBe(false)
		expect(connectionRefusal("a", "b", [], aFeedsB)).toBeNull()
	})
	it("without the dependency check it allows it, as before", () => {
		expect(connectionRefusal("b", "a", [])).toBeNull()
	})
	it("the flow loop's own text still wins for an edge cycle", () => {
		expect(connectionRefusal("b", "a", [{ source: "a", target: "b" }], aFeedsB)).toBe("That would loop the response back on itself.")
	})
})

describe("paste drops the current item with a dangling for-each (PB-11)", () => {
	function clip(canvas: string): Clipboard {
		return {
			nodes: [
				{
					id: "cm",
					type: "alert_comment",
					position: { x: 0, y: 0 },
					bindings: { body: { item: "ip" }, keep: "Hello", whole: { item: "" } },
					foreach: { node: "es", path: "events" },
					params: {},
					name: "add_comment_1",
					notes: null
				}
			],
			edges: [],
			anchor: { x: 0, y: 0 },
			canvas
		}
	}

	it("into another canvas: the loop and both current-item inputs are cleared and named; a typed value is kept", () => {
		const r = remapClipboard(clip("canvas-a"), { existingIds: new Set(["es"]), newId: () => "n1", taken: new Set(), at: { x: 0, y: 0 }, canvas: "canvas-b" })
		const n = r.nodes[0]
		expect(n.foreach).toBeNull()
		expect(n.bindings).toEqual({ body: "", keep: "Hello", whole: "" })
		expect(r.cleared).toBe(3)
		expect(r.clearedInputs).toEqual([
			{ block: "add_comment_1", input: "for each" },
			{ block: "add_comment_1", input: "body" },
			{ block: "add_comment_1", input: "whole" }
		])
	})

	it("on the same canvas with the looped block still there: the loop and the current item are kept", () => {
		const r = remapClipboard(clip("canvas-a"), { existingIds: new Set(["es"]), newId: () => "n1", taken: new Set(), at: { x: 0, y: 0 }, canvas: "canvas-a" })
		const n = r.nodes[0]
		expect(n.foreach).toEqual({ node: "es", path: "events" })
		expect(n.bindings).toEqual({ body: { item: "ip" }, keep: "Hello", whole: { item: "" } })
		expect(r.cleared).toBe(0)
	})
})

describe("discoverPaths and the path grammar (PB-11)", () => {
	it("flags a key outside the grammar without walking into it, and keeps item fields the grammar can name", () => {
		const leaves = discoverPaths({
			"hits": [{ "@timestamp": 1, "ip": "x", "Process Name": "p", "a-b": 2 }],
			"Process Name": "a",
			"a:b": 1,
			"ok": { "x y": 1, "fine": 2 },
			"a.b": { c: 1 },
			"plain": 3
		})
		const by = new Map(leaves.map(l => [l.path, l]))
		for (const p of ["Process Name", "a:b", "ok.x y", "a.b"]) expect(by.get(p)?.unaddressable, p).toBe(true)
		expect(by.has("a.b.c")).toBe(false)
		for (const p of ["hits", "ok.fine", "plain"]) expect(by.get(p)?.unaddressable, p).toBeUndefined()
		expect(by.get("hits")?.itemFields).toEqual(["ip", "a-b"])
	})
	it("a list under a key the grammar can't name offers none of its items' fields", () => {
		const leaves = discoverPaths({ "@hits": [{ ip: "1.2.3.4" }], "my rows": [{ ip: "x", a: 1 }] })
		const by = new Map(leaves.map(l => [l.path, l]))
		for (const p of ["@hits", "my rows"]) {
			expect(by.get(p)?.unaddressable, p).toBe(true)
			expect(by.get(p)?.itemFields, p).toEqual([])
		}
	})
})

describe("datapathPicker keeps to the path grammar (PB-11)", () => {
	beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
	afterEach(() => vi.unstubAllGlobals())

	function def(type: string, risk: string, inputs: PlaybookNodeInputDef[] = []): PlaybookNodeType {
		return { type, label: type, category: "enrichment", description: "", inputs, required_scopes: ["analyst"], output_kind: "generic", risk, taint: "untrusted" }
	}
	const BODY: PlaybookNodeInputDef = { name: "body", label: "Body", kind: "literal", required: true }
	const COMMENT: BuilderNode = { id: "cm", type: "playbook", position: { x: 0, y: 0 }, data: { def: def("alert_comment", "write", [BODY]), bindings: {}, result: null, params: {}, foreach: null } }
	const ES: BuilderNode = {
		id: "es",
		type: "playbook",
		position: { x: 0, y: 0 },
		data: {
			def: def("event_search", "read"),
			bindings: {},
			result: { status: "ok", data: { "rows": [{ "@timestamp": 1 }], "Process Name": "p", "last_analysis_stats": { malicious: 3 } } },
			params: {},
			foreach: null
		}
	} as BuilderNode

	function render(mode: "input" | "foreach" = "input") {
		const writers = { onBindSelect: vi.fn(), setNodeRefPath: vi.fn(), setItemRefPath: vi.fn(), setForeachNode: vi.fn(), setForeachPath: vi.fn() }
		const ctx = {
			nodes: ref([COMMENT, ES]),
			edges: ref([]),
			nodeLabels: ref({ cm: "add_comment_1", es: "event_search_1" }),
			entities: reactive({ ip: "" }),
			ENTITY_TYPES: [{ key: "ip", label: "IP", placeholder: "IP address" }],
			...writers
		}
		const global = { provide: { [BuilderKey]: ctx } }
		const w =
			mode === "input"
				? mount(DatapathPicker, { props: { node: COMMENT, input: BODY, mode: "input" }, global })
				: mount(DatapathPicker, { props: { node: COMMENT, input: null, mode: "foreach" }, global })
		return { w, writers }
	}

	async function intoEventSearch(w: ReturnType<typeof render>["w"]) {
		const row = w.findAll("button.rb-dp-row").find(b => b.text().includes("event_search_1"))
		await row?.trigger("click")
	}

	function leaf(w: ReturnType<typeof render>["w"], path: string) {
		const l = w.findAll(".rb-dp-leaf").find(x => x.find(".rb-dp-leaf-path").text() === `event_search_1:${path}`)
		if (!l) throw new Error(`no leaf ${path}`)
		return l
	}

	it("a key outside the grammar says why and offers no pick; a list's 'Use whole list' too", async () => {
		const { w, writers } = render()
		await intoEventSearch(w)
		const bad = leaf(w, "Process Name")
		expect(bad.find("[data-test='dp-unaddressable']").text()).toBe(UNADDRESSABLE_NOTE)
		const use = bad.findAll("button.rb-dp-act").find(b => b.text().includes("Use this field"))
		expect(use?.attributes("disabled")).toBeDefined()
		// rows is addressable, its item's "@timestamp" isn't offered as "First item's"
		const rows = leaf(w, "rows")
		expect(rows.findAll("button.rb-dp-act").map(x => x.text())).not.toContain("First item's @timestamp")
		expect(rows.findAll("button.rb-dp-act").some(x => x.text().includes("@timestamp"))).toBe(false)
		expect(writers.setNodeRefPath).not.toHaveBeenCalled()
	})

	it("a list under a bad key: 'Use whole list' is disabled", async () => {
		const { w } = render()
		ES.data.result = { status: "ok", data: { "my rows": [{ ip: "x" }] } } as BuilderNode["data"]["result"]
		await intoEventSearch(w)
		const l = leaf(w, "my rows")
		const whole = l.findAll("button.rb-dp-act").find(b => b.text().includes("Use whole list"))
		expect(whole?.attributes("disabled")).toBeDefined()
		ES.data.result = { status: "ok", data: { "rows": [{ "@timestamp": 1 }], "Process Name": "p", "last_analysis_stats": { malicious: 3 } } } as BuilderNode["data"]["result"]
	})

	it("a custom path outside the grammar disables Use and names the allowed characters; a good one is used", async () => {
		const { w, writers } = render()
		await intoEventSearch(w)
		const custom = w.find('input[aria-label="Custom datapath"]')
		const useBtn = () => w.findAll("button.rb-dp-act").find(b => b.text().trim() === "Use")
		for (const bad of ["results[0].ip", "rows.0.Process Name", "hits.0.@timestamp", "a:b"]) {
			await custom.setValue(bad)
			expect(useBtn()?.attributes("disabled"), bad).toBeDefined()
			expect(w.find("[data-test='dp-custom-note']").text(), bad).toBe(CUSTOM_PATH_GRAMMAR_NOTE)
			await useBtn()?.trigger("click")
		}
		expect(writers.setNodeRefPath).not.toHaveBeenCalled()
		// a "*" keeps its own note
		await custom.setValue("rows.*.ip")
		expect(w.find("[data-test='dp-custom-note']").text()).toContain("can't resolve \"*\"")
		await custom.setValue("last_analysis_stats.malicious")
		expect(useBtn()?.attributes("disabled")).toBeUndefined()
		await useBtn()?.trigger("click")
		expect(writers.setNodeRefPath).toHaveBeenCalledWith(COMMENT, "body", "last_analysis_stats.malicious")
	})
	const GOOD_RESULT = { status: "ok", data: { "rows": [{ "@timestamp": 1 }], "Process Name": "p", "last_analysis_stats": { malicious: 3 } } } as BuilderNode["data"]["result"]

	it("a list under a bad key: no 'First item's' field, 'Run once per item' disabled, Enter writes nothing", async () => {
		ES.data.result = { status: "ok", data: { "@hits": [{ ip: "1.2.3.4" }] } } as BuilderNode["data"]["result"]
		try {
			const { w, writers } = render()
			await intoEventSearch(w)
			const l = leaf(w, "@hits")
			const acts = l.findAll("button.rb-dp-act")
			expect(acts.some(b => b.text().includes("First item's"))).toBe(false)
			const perItem = acts.find(b => b.text().includes("Run once per item"))
			expect(perItem?.attributes("disabled")).toBeDefined()
			for (const b of acts) await b.trigger("click")
			await l.trigger("mouseenter")
			await w.find(".rb-dp").trigger("keydown", { key: "Enter" })
			for (const fn of Object.values(writers)) expect(fn).not.toHaveBeenCalled()
			expect(w.emitted("close")).toBeUndefined()
		} finally {
			ES.data.result = GOOD_RESULT
		}
	})

	it("for-each mode: a list under a bad key can't be looped over, by click or Enter; a good one can", async () => {
		ES.data.result = { status: "ok", data: { "@hits": [{ ip: "1.2.3.4" }], "hits": [{ ip: "5.6.7.8" }] } } as BuilderNode["data"]["result"]
		try {
			const { w, writers } = render("foreach")
			await intoEventSearch(w)
			const bad = leaf(w, "@hits")
			const loop = bad.findAll("button.rb-dp-act").find(b => b.text().includes("Loop over this list"))
			expect(loop?.attributes("disabled")).toBeDefined()
			await loop?.trigger("click")
			await bad.trigger("mouseenter")
			await w.find(".rb-dp").trigger("keydown", { key: "Enter" })
			expect(writers.setForeachNode).not.toHaveBeenCalled()
			expect(writers.setForeachPath).not.toHaveBeenCalled()
			const good = leaf(w, "hits")
			await good.findAll("button.rb-dp-act").find(b => b.text().includes("Loop over this list"))?.trigger("click")
			expect(writers.setForeachPath).toHaveBeenCalledWith(COMMENT, "hits")
		} finally {
			ES.data.result = GOOD_RESULT
		}
	})
})
