import type { GraphSnapshot, HistoryEdgeInput, HistoryNodeInput } from "../history"
/**
 * Undo / redo (D19), the pure core. The ring buffer returns the prior/next key and null at both ends, coalesces
 * a burst within 500ms into one step, caps its depth by dropping the oldest, and clears the redo tail on a new
 * edit. cloneGraph snapshots structure only (never a block's live result or an edge's id) and rounds positions,
 * so two equal canvases serialize byte-for-byte and a result-only change never moves the key. restoreGraph round
 * -trips bindings/for-each/names/notes/params/edges and DROPS a block whose type left the registry — the data
 * proof of "delete N, Ctrl+Z brings them back with edges and bindings; Ctrl+Shift+Z deletes them again".
 */
import { describe, expect, it } from "vitest"
import { cloneGraph, createHistory, restoreGraph, snapshotKey } from "../history"

interface TestNode extends HistoryNodeInput {
	data: HistoryNodeInput["data"] & { result?: unknown }
}
interface TestEdge extends HistoryEdgeInput {
	id?: string
}

function node(id: string, type: string, over: Partial<TestNode["data"]> = {}, pos = { x: 10, y: 20 }): TestNode {
	return {
		id,
		position: pos,
		data: { def: { type }, bindings: {}, foreach: null, params: {}, name: null, nameCustom: false, notes: undefined, ...over }
	}
}

const DEFS = { decision: { type: "decision" }, action: { type: "action" }, extract: { type: "extract" } }

describe("createHistory ring buffer", () => {
	it("returns the prior / next key and null at both ends", () => {
		const h = createHistory()
		h.record("s0", 0)
		h.record("a", 1000)
		h.record("b", 2000)
		expect(h.current()).toBe("b")
		expect(h.redo()).toBe(null)
		expect(h.undo()).toBe("a")
		expect(h.undo()).toBe("s0")
		expect(h.undo()).toBe(null)
		expect(h.redo()).toBe("a")
		expect(h.redo()).toBe("b")
		expect(h.redo()).toBe(null)
	})

	it("coalesces two records within 500ms into one undo step; >500ms are two", () => {
		const burst = createHistory({ coalesceMs: 500 })
		burst.record("s0", 0)
		burst.record("a", 1000)
		burst.record("b", 1200) // 200ms after "a" → replaces it
		expect(burst.current()).toBe("b")
		expect(burst.undo()).toBe("s0") // one step back to before the burst
		expect(burst.canUndo()).toBe(false)

		const apart = createHistory({ coalesceMs: 500 })
		apart.record("s0", 0)
		apart.record("a", 1000)
		apart.record("b", 2000) // 1000ms after "a" → a separate step
		expect(apart.undo()).toBe("a")
		expect(apart.undo()).toBe("s0")
	})

	it("ignores a record equal to the current top", () => {
		const h = createHistory()
		h.record("a", 0)
		h.record("a", 5000)
		expect(h.undo()).toBe(null) // still a single entry
	})

	it("caps the depth, dropping the oldest", () => {
		const h = createHistory({ limit: 3, coalesceMs: 0 })
		for (let i = 0; i < 6; i++) h.record(`k${i}`, i * 1000)
		expect(h.current()).toBe("k5")
		expect(h.undo()).toBe("k4")
		expect(h.undo()).toBe("k3")
		expect(h.undo()).toBe(null) // k0..k2 were shifted out
	})

	it("clears the redo tail on a new edit after an undo", () => {
		const h = createHistory({ coalesceMs: 0 })
		h.record("a", 0)
		h.record("b", 1000)
		h.record("c", 2000)
		expect(h.undo()).toBe("b")
		expect(h.undo()).toBe("a")
		h.record("d", 3000) // branches off "a": "b"/"c" are discarded
		expect(h.redo()).toBe(null)
		expect(h.undo()).toBe("a")
		expect(h.redo()).toBe("d")
	})

	it("reset re-seeds and the next edit is a fresh step", () => {
		const h = createHistory({ coalesceMs: 500 })
		h.record("a", 0)
		h.reset("seed")
		expect(h.current()).toBe("seed")
		expect(h.undo()).toBe(null)
		h.record("next", 10) // within 500ms of reset, but reset never coalesces into the seed
		expect(h.undo()).toBe("seed")
	})
})

describe("cloneGraph", () => {
	it("rounds positions and excludes a block's result and an edge's id", () => {
		const nodes: TestNode[] = [node("a", "action", { result: { status: "ok" } }, { x: 10.6, y: 20.4 })]
		const edges: TestEdge[] = [{ id: "e1", source: "a", target: "a", branch: "true" }]
		const snap = cloneGraph(nodes, edges, "TB")
		expect(snap.nodes[0].position).toEqual({ x: 11, y: 20 })
		expect("result" in snap.nodes[0]).toBe(false)
		expect("id" in snap.edges[0]).toBe(false)
		expect(snap.edges[0]).toEqual({ source: "a", target: "a", branch: "true" })
	})

	it("two equal canvases serialize byte-for-byte; a result-only change does not move the key", () => {
		const a: TestNode[] = [node("a", "action", { result: null }, { x: 10, y: 20 })]
		const b: TestNode[] = [node("a", "action", { result: { status: "running" } }, { x: 10, y: 20 })]
		expect(snapshotKey(cloneGraph(a, [], "TB"))).toBe(snapshotKey(cloneGraph(b, [], "TB")))
	})

	it("an edge re-brand (a new id) does not move the key", () => {
		const edges1: TestEdge[] = [{ id: "e1", source: "a", target: "b", branch: "true" }]
		const edges2: TestEdge[] = [{ id: "e2", source: "a", target: "b", branch: "true" }]
		const nodes = [node("a", "action"), node("b", "action")]
		expect(snapshotKey(cloneGraph(nodes, edges1, "TB"))).toBe(snapshotKey(cloneGraph(nodes, edges2, "TB")))
	})
})

describe("restoreGraph", () => {
	it("round-trips bindings, for-each, name, nameCustom, params, notes and edge branch", () => {
		const nodes: TestNode[] = [
			node("a", "decision", { name: "decision_1", nameCustom: true }, { x: 0, y: 0 }),
			node(
				"b",
				"action",
				{
					bindings: { ip: { node: "a", path: "verdict" }, host: { entity: "host" } },
					foreach: { node: "a", path: "items" },
					params: { timeout: "30" },
					name: "isolate_1",
					nameCustom: false,
					notes: "handle with care"
				},
				{ x: 0, y: 260 }
			)
		]
		const edges: TestEdge[] = [{ source: "a", target: "b", branch: "true" }]
		const snap = cloneGraph(nodes, edges, "LR")
		const out = restoreGraph(snap, DEFS)
		expect(out.nodes).toHaveLength(2)
		const b = out.nodes[1]
		expect(b.data.def).toBe(DEFS.action)
		expect(b.data.result).toBe(null)
		expect(b.data.bindings).toEqual({ ip: { node: "a", path: "verdict" }, host: { entity: "host" } })
		expect(b.data.foreach).toEqual({ node: "a", path: "items" })
		expect(b.data.params).toEqual({ timeout: "30" })
		expect(b.data.name).toBe("isolate_1")
		expect(b.data.nameCustom).toBe(false)
		expect(b.data.notes).toBe("handle with care")
		expect(out.edges).toEqual([{ source: "a", target: "b", branch: "true" }])
		const a = out.nodes[0]
		expect(a.data.name).toBe("decision_1")
		expect(a.data.nameCustom).toBe(true)
	})

	it("drops a block whose type is no longer in the registry, and its edges", () => {
		const nodes = [node("a", "action", {}, { x: 0, y: 0 }), node("g", "ghost", {}, { x: 0, y: 260 })]
		const edges: TestEdge[] = [{ source: "a", target: "g", branch: null as unknown as string }]
		const snap = cloneGraph(nodes, edges, "TB")
		const out = restoreGraph(snap, DEFS)
		expect(out.nodes.map(n => n.id)).toEqual(["a"])
		expect(out.edges).toEqual([])
	})

	it("a full snapshot round-trips the whole graph key", () => {
		const nodes = [node("a", "action", { name: "action_1" }), node("b", "extract", { name: "extract_1" })]
		const edges: TestEdge[] = [{ source: "a", target: "b", branch: null as unknown as string }]
		const snap = cloneGraph(nodes, edges, "TB")
		const restored = restoreGraph(snap, DEFS)
		// Re-snapshot the restored graph the way the builder would (FlowNode shape): the key is identical.
		const resnap: GraphSnapshot = cloneGraph(
			restored.nodes.map(n => ({ id: n.id, position: n.position, data: { def: n.data.def as { type: string }, bindings: n.data.bindings, foreach: n.data.foreach, params: n.data.params, name: n.data.name ?? null, nameCustom: n.data.nameCustom, notes: n.data.notes } })),
			restored.edges,
			"TB"
		)
		expect(snapshotKey(resnap)).toBe(snapshotKey(snap))
	})
})

describe("undo is never overwritten, and discrete steps stand alone", () => {
	it("an edit right after an undo (inside the 500ms window) is a new step, not a rewrite of the undone-to state", () => {
		const h = createHistory({ coalesceMs: 500 })
		h.reset("S0")
		h.record("S1", 1000)
		h.record("S2", 2000)
		expect(h.undo()).toBe("S1") // 150ms after S2
		h.record("S1-drag", 2300) // 300ms after S2: would have coalesced into S1 before
		expect(h.current()).toBe("S1-drag")
		expect(h.undo()).toBe("S1")
		expect(h.undo()).toBe("S0")
	})

	it("an edit right after a redo is a new step too", () => {
		const h = createHistory({ coalesceMs: 500 })
		h.reset("S0")
		h.record("S1", 1000)
		h.undo()
		expect(h.redo()).toBe("S1")
		h.record("S2", 1100)
		expect(h.undo()).toBe("S1")
	})

	it("two quick adds (discrete) are two undo steps", () => {
		const h = createHistory({ coalesceMs: 500 })
		h.reset("S0")
		h.record("add-1", 1000, true)
		h.record("add-2", 1100, true)
		expect(h.undo()).toBe("add-1")
		expect(h.undo()).toBe("S0")
	})

	it("a delete right after a drag, and a drag right after a delete, stay separate steps", () => {
		const h = createHistory({ coalesceMs: 500 })
		h.reset("S0")
		h.record("drag", 1000)
		h.record("deleted", 1200, true)
		h.record("drag-after", 1300)
		expect(h.undo()).toBe("deleted")
		expect(h.undo()).toBe("drag")
		expect(h.undo()).toBe("S0")
	})

	it("typing is still one step", () => {
		const h = createHistory({ coalesceMs: 500 })
		h.reset("S0")
		h.record("n", 1000)
		h.record("na", 1100)
		h.record("nam", 1200)
		expect(h.undo()).toBe("S0")
	})
})

describe("delete three blocks, undo, redo (the builder's path through the buffer)", () => {
	it("ctrl+Z brings them back with edges and bindings; Ctrl+Shift+Z deletes them again", () => {
		const nodes = [
			node("vt", "action", { name: "action_1" }, { x: 0, y: 0 }),
			node("dec", "decision", { name: "decision_1", bindings: { left: { node: "vt", path: "malicious" } } }, { x: 0, y: 200 }),
			node("x1", "extract", { name: "extract_1", bindings: { text: { node: "dec", path: "out" } } }, { x: -100, y: 400 }),
			node("x2", "extract", { name: "extract_2", foreach: { node: "vt", path: "items" } }, { x: 100, y: 400 })
		]
		const edges: TestEdge[] = [
			{ source: "vt", target: "dec" },
			{ source: "dec", target: "x1", branch: "true" },
			{ source: "dec", target: "x2", branch: "false" }
		]
		const before = snapshotKey(cloneGraph(nodes, edges, "TB"))
		const gone = new Set(["dec", "x1", "x2"])
		const after = snapshotKey(
			cloneGraph(
				nodes.filter(n => !gone.has(n.id)),
				edges.filter(e => !gone.has(e.source) && !gone.has(e.target)),
				"TB"
			)
		)
		const h = createHistory()
		h.reset(before)
		h.record(after, 1000, true)
		const undone = h.undo()
		expect(undone).toBe(before)
		const restored = restoreGraph(JSON.parse(undone as string), DEFS)
		expect(restored.nodes.map(n => n.id)).toEqual(["vt", "dec", "x1", "x2"])
		expect(restored.edges).toEqual([
			{ source: "vt", target: "dec", branch: null },
			{ source: "dec", target: "x1", branch: "true" },
			{ source: "dec", target: "x2", branch: "false" }
		])
		expect(restored.nodes[1].data.bindings).toEqual({ left: { node: "vt", path: "malicious" } })
		expect(restored.nodes[2].data.bindings).toEqual({ text: { node: "dec", path: "out" } })
		expect(restored.nodes[3].data.foreach).toEqual({ node: "vt", path: "items" })
		const redone = h.redo()
		expect(redone).toBe(after)
		expect(restoreGraph(JSON.parse(redone as string), DEFS).nodes.map(n => n.id)).toEqual(["vt"])
	})
})

// DE-2: a layout correction swaps the current state in place, never an undo step of its own.
describe("replaceCurrent", () => {
	it("swaps the top without a new step, keeping undo, redo and the redo tail", () => {
		const h = createHistory({ coalesceMs: 500 })
		h.reset("a")
		h.record("b", 1000)
		h.record("c", 5000)
		expect(h.undo()).toBe("b")
		h.replaceCurrent("b2")
		expect(h.current()).toBe("b2")
		expect(h.canUndo()).toBe(true)
		expect(h.canRedo()).toBe(true)
		expect(h.redo()).toBe("c")
		expect(h.undo()).toBe("b2")
	})
	it("a record right after it is its own step, so undo returns the corrected state", () => {
		const h = createHistory({ coalesceMs: 500 })
		h.reset("seed")
		h.record("edit", 1000)
		h.replaceCurrent("edit-fixed")
		h.record("next", 1010) // inside the coalesce window, but never merged into the correction
		expect(h.undo()).toBe("edit-fixed")
		expect(h.undo()).toBe("seed")
	})
	it("does nothing on an empty buffer", () => {
		const h = createHistory()
		h.replaceCurrent("x")
		expect(h.current()).toBe(null)
		expect(h.canUndo()).toBe(false)
	})
})
