/**
 * D36: graph operations that never lose data. duplicateBlockData keeps the for-each and notes (deep-cloned);
 * removeBlocks clears every NodeRef / for-each a survivor held to a removed block (and the loop's ItemRefs), names
 * them for the toast, and rebuilds only the affected nodes; descendantsOf (datapaths) is what keeps a binding
 * picker from offering a downstream block (a cycle).
 */
import type { GraphNodeLike } from "../datapaths"
import type { GraphOpsNode } from "../graphOps"
import { describe, expect, it } from "vitest"
import { descendantsOf } from "../datapaths"
import { clearedToast, duplicateBlockData, removeBlocks } from "../graphOps"

describe("duplicateBlockData", () => {
	it("keeps bindings, params, for-each and notes, deep-cloned", () => {
		const src = {
			bindings: { host: { node: "a", path: "items" }, note: "x" },
			params: { parameters: '{"k":"v"}' },
			foreach: { node: "a", path: "items" },
			notes: "why this block"
		}
		const copy = duplicateBlockData(src)
		expect(copy).toEqual(src)
		;(copy.bindings.host as { node: string }).node = "changed"
		if (copy.foreach) copy.foreach.path = "other"
		if (copy.params) copy.params.parameters = "{}"
		expect(src.bindings.host).toEqual({ node: "a", path: "items" })
		expect(src.foreach).toEqual({ node: "a", path: "items" })
		expect(src.params.parameters).toBe('{"k":"v"}')
	})

	it("a block without a loop or notes copies as such", () => {
		const copy = duplicateBlockData({ bindings: {}, params: {} })
		expect(copy.foreach).toBeNull()
		expect("notes" in copy).toBe(false)
	})
})

function node(id: string, data: GraphOpsNode["data"]): GraphOpsNode {
	return { id, data }
}

describe("removeBlocks", () => {
	const labels: Record<string, string> = { a: "fetch_1", b: "loop_1", c: "keep_1", d: "other_1" }
	const labelOf = (id: string) => labels[id] ?? id

	it("clears a NodeRef and a for-each (with its ItemRefs) pointing at a removed block, and lists them", () => {
		const a = node("a", { bindings: {} })
		const b = node("b", {
			bindings: { host: { node: "a", path: "x" }, user: { item: "name" }, ip: { entity: "ip" } },
			foreach: { node: "a", path: "items" }
		})
		const c = node("c", { bindings: { host: { node: "d", path: "" } } })
		const d = node("d", { bindings: {} })
		const { nodes, cleared } = removeBlocks([a, b, c, d], ["a"], labelOf)
		expect(nodes.map(n => n.id)).toEqual(["b", "c", "d"])
		const nb = nodes[0]
		expect(nb.data.bindings).toEqual({ host: "", user: "", ip: { entity: "ip" } })
		expect(nb.data.foreach).toBeNull()
		expect(cleared).toEqual([
			{ block: "loop_1", input: "host" },
			{ block: "loop_1", input: "for each" },
			{ block: "loop_1", input: "user" }
		])
	})

	it("rebuilds only the affected nodes; untouched ones keep their identity, and the source is not mutated", () => {
		const a = node("a", { bindings: {} })
		const b = node("b", { bindings: { host: { node: "a", path: "x" } } })
		const c = node("c", { bindings: { host: { node: "d", path: "" } } })
		const d = node("d", { bindings: {} })
		const { nodes } = removeBlocks([a, b, c, d], new Set(["a"]), labelOf)
		expect(nodes[0]).not.toBe(b)
		expect(nodes[0].data).not.toBe(b.data)
		expect(b.data.bindings.host).toEqual({ node: "a", path: "x" })
		expect(nodes[1]).toBe(c)
		expect(nodes[2]).toBe(d)
		// a NodeRef to a surviving block stays as it was
		expect(nodes[1].data.bindings.host).toEqual({ node: "d", path: "" })
	})

	it("removing several blocks at once clears references to any of them", () => {
		const a = node("a", { bindings: {} })
		const d = node("d", { bindings: {} })
		const c = node("c", { bindings: { one: { node: "a", path: "" }, two: { node: "d", path: "" } } })
		const { nodes, cleared } = removeBlocks([a, d, c], ["a", "d"], labelOf)
		expect(nodes).toHaveLength(1)
		expect(nodes[0].data.bindings).toEqual({ one: "", two: "" })
		expect(cleared.map(x => x.input)).toEqual(["one", "two"])
	})

	it("nothing to clear: the same node objects, no entries", () => {
		const a = node("a", { bindings: {} })
		const c = node("c", { bindings: { host: "literal" } })
		const { nodes, cleared } = removeBlocks([a, c], ["a"], labelOf)
		expect(nodes).toEqual([c])
		expect(nodes[0]).toBe(c)
		expect(cleared).toEqual([])
	})
})

describe("clearedToast", () => {
	it("names every input to bind again, whole", () => {
		expect(clearedToast(1, [{ block: "loop_1", input: "host" }, { block: "loop_1", input: "for each" }])).toBe(
			"Deleted 1 block; 2 references to it cleared. Bind again: loop_1 · host, loop_1 · for each"
		)
		expect(clearedToast(2, [{ block: "c_1", input: "x" }])).toBe("Deleted 2 blocks; 1 reference to them cleared. Bind again: c_1 · x")
	})

	it("is empty when nothing was cleared", () => {
		expect(clearedToast(3, [])).toBe("")
	})
})

function gnode(id: string, bindings: GraphNodeLike["data"]["bindings"] = {}, foreach: { node: string; path?: string } | null = null): GraphNodeLike {
	return { id, data: { def: { type: "format", inputs: [] }, bindings, foreach } }
}

describe("descendantsOf (D36: the binding pickers' cycle guard)", () => {
	it("follows NodeRef bindings, for-each and flow edges downstream, excluding the node itself", () => {
		const nodes = [
			gnode("a"),
			gnode("b", { x: { node: "a", path: "" } }),
			gnode("c", {}, { node: "b", path: "items" }),
			gnode("d"),
			gnode("e")
		]
		const edges = [{ source: "c", target: "d" }]
		expect([...descendantsOf("a", nodes, edges)].sort()).toEqual(["b", "c", "d"])
		expect([...descendantsOf("c", nodes, edges)]).toEqual(["d"])
		expect(descendantsOf("e", nodes, edges).size).toBe(0)
	})

	it("is cycle-safe", () => {
		const nodes = [gnode("a", { x: { node: "b", path: "" } }), gnode("b", { y: { node: "a", path: "" } })]
		expect([...descendantsOf("a", nodes, [])]).toEqual(["b"])
	})
})

describe("removeBlocks: input labels (D36)", () => {
	it("names each cleared input by its label, the key when the label is missing", () => {
		const a = node("a", { bindings: {} })
		const b = node("b", { bindings: { host: { node: "a", path: "x" }, raw: { node: "a", path: "" } } })
		const labels: Record<string, string> = { host: "Host name" }
		const { cleared } = removeBlocks([a, b], ["a"], id => id, (_n, key) => labels[key] ?? "")
		expect(cleared).toEqual([
			{ block: "b", input: "Host name" },
			{ block: "b", input: "raw" }
		])
	})
})
