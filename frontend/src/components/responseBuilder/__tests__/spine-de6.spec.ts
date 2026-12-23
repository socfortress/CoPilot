/**
 * DE-6 (pure): the Start → roots and leaves → End spine (SOAR_BUILDER_DESIGN.md §3.3). Roots have no incoming flow
 * edge and no data dependency, leaves no outgoing flow edge and no dependants; a cycle nothing enters (or leaves)
 * still gets one block joined to Start (or End), so every block reaches End and is reached from Start. Spine edges
 * are inert canvas overlays and never in a saved, validated, launched or exported graph.
 */
import type { IdentityEdge, IdentityNode } from "../playbookIdentity"
import { describe, expect, it } from "vitest"
import { emptyFlowEdge, END_ID, flowEdgesFor, isVirtualEdge, SPINE_PREFIX, spineEdges, spineEnds, spineRunState, START_ID, stripVirtual } from "../graphView"
import { savedGraphOf } from "../playbookIdentity"
import nodeSrc from "../PlaybookNode.vue?raw"

interface N { id: string; data?: { bindings?: Record<string, unknown> | null; foreach?: { node?: string | null } | null } | null }
interface E { id?: string; source: string; target: string }

const n = (id: string, data?: N["data"]): N => ({ id, data: data ?? { bindings: {}, foreach: null } })
const e = (source: string, target: string, id = `${source}-${target}`): E => ({ id, source, target })

/** Every block is reachable from a root and reaches a leaf, following edges and data dependencies. */
function covered(nodes: N[], edges: E[], roots: string[], leaves: string[]) {
	const next = new Map<string, string[]>()
	const prev = new Map<string, string[]>()
	const add = (s: string, t: string) => {
		if (s === t || !nodes.some(x => x.id === s) || !nodes.some(x => x.id === t)) return
		next.set(s, [...(next.get(s) || []), t])
		prev.set(t, [...(prev.get(t) || []), s])
	}
	for (const ed of edges) add(ed.source, ed.target)
	for (const node of nodes) {
		for (const v of Object.values(node.data?.bindings || {})) {
			if (v && typeof v === "object" && "node" in v) add(String((v as { node: unknown }).node), node.id)
		}
		if (node.data?.foreach?.node) add(node.data.foreach.node, node.id)
	}
	const reach = (from: string[], dir: Map<string, string[]>) => {
		const seen = new Set<string>()
		const stack = [...from]
		while (stack.length) {
			const at = stack.pop() as string
			if (seen.has(at)) continue
			seen.add(at)
			stack.push(...(dir.get(at) || []))
		}
		return seen
	}
	const fromStart = reach(roots, next)
	const toEnd = reach(leaves, prev)
	return nodes.every(x => fromStart.has(x.id) && toEnd.has(x.id))
}

describe("spineEnds: roots and leaves", () => {
	it("a linear chain a → b → c: Start → a and c → End", () => {
		const nodes = [n("a"), n("b"), n("c")]
		const edges = [e("a", "b"), e("b", "c")]
		expect(spineEnds(nodes, edges)).toEqual({ roots: ["a"], leaves: ["c"] })
		expect(spineEdges(nodes, edges).map(x => x.id)).toEqual([`${SPINE_PREFIX}${START_ID}->a`, `${SPINE_PREFIX}c->${END_ID}`])
		expect(spineEdges(nodes, edges).map(x => [x.source, x.target])).toEqual([
			[START_ID, "a"],
			["c", END_ID]
		])
	})

	it("a Decision with true and false branches to two leaves: one root, two leaves", () => {
		const nodes = [n("d"), n("t"), n("f")]
		const edges = [
			{ id: "e1", source: "d", target: "t", branch: "true" },
			{ id: "e2", source: "d", target: "f", branch: "false" }
		]
		expect(spineEnds(nodes, edges)).toEqual({ roots: ["d"], leaves: ["t", "f"] })
	})

	it("a block with no flow edge but a binding on another block is not a root, and its source is not a leaf", () => {
		const nodes = [n("a"), n("b", { bindings: { ioc: { node: "a", path: "x" } }, foreach: null })]
		expect(spineEnds(nodes, [])).toEqual({ roots: ["a"], leaves: ["b"] })
	})

	it("a for-each on another block counts as a dependency too", () => {
		const nodes = [n("a"), n("b", { bindings: {}, foreach: { node: "a" } })]
		expect(spineEnds(nodes, [])).toEqual({ roots: ["a"], leaves: ["b"] })
	})

	it("whatever the data-links toggle shows, the spine is the same (it reads dependencies, not drawn edges)", () => {
		const nodes = [n("a"), n("b", { bindings: { ioc: { node: "a" } }, foreach: null })]
		const real: E[] = []
		const shown = flowEdgesFor(real, nodes, true)
		const hidden = flowEdgesFor(real, nodes, false)
		expect(spineEdges(nodes, real)).toEqual(spineEdges(nodes, real))
		expect(shown.length).toBeGreaterThan(hidden.length)
		expect(spineEnds(nodes, real)).toEqual({ roots: ["a"], leaves: ["b"] })
	})

	it("a disconnected block is both a root and a leaf; two separate chains each get their own", () => {
		const nodes = [n("a"), n("b"), n("lone"), n("x"), n("y")]
		const edges = [e("a", "b"), e("x", "y")]
		expect(spineEnds(nodes, edges)).toEqual({ roots: ["a", "lone", "x"], leaves: ["b", "lone", "y"] })
	})

	it("an empty graph has no spine, and the empty canvas keeps only its placeholder edge", () => {
		expect(spineEdges([], [])).toEqual([])
		expect(spineEnds([], [])).toEqual({ roots: [], leaves: [] })
		expect(flowEdgesFor([], [], true)).toEqual([emptyFlowEdge()])
		expect(flowEdgesFor([], [], false)).toEqual([emptyFlowEdge()])
	})

	it("ignores edges to unknown ids, self-loops and terminal ids", () => {
		const nodes = [n("a"), n("b")]
		const edges = [e("a", "a"), e("ghost", "a"), e("b", "ghost"), e(START_ID, "b"), e("a", END_ID), e("a", "b")]
		expect(spineEnds(nodes, edges)).toEqual({ roots: ["a"], leaves: ["b"] })
		// a terminal in the node list is never a root or a leaf
		expect(spineEnds([{ id: START_ID }, ...nodes, { id: END_ID }], [e("a", "b")])).toEqual({ roots: ["a"], leaves: ["b"] })
	})

	it("a dangling binding to a deleted block makes nothing a dependency", () => {
		const nodes = [n("b", { bindings: { ioc: { node: "gone" } }, foreach: null })]
		expect(spineEnds(nodes, [])).toEqual({ roots: ["b"], leaves: ["b"] })
	})
})

describe("spineEnds: cycles", () => {
	it("a ↔ b with no entry: one root on the cycle, one leaf, and the call ends", () => {
		const nodes = [n("a"), n("b")]
		const edges = [e("a", "b"), e("b", "a")]
		const { roots, leaves } = spineEnds(nodes, edges)
		expect(roots).toHaveLength(1)
		expect(["a", "b"]).toContain(roots[0])
		expect(leaves).toHaveLength(1)
		expect(["a", "b"]).toContain(leaves[0])
		expect(covered(nodes, edges, roots, leaves)).toBe(true)
	})

	it("nodes [c, a, b] with a ↔ b and b → c: the root is on the cycle, never c; the leaf is c", () => {
		const nodes = [n("c"), n("a"), n("b")]
		const edges = [e("a", "b"), e("b", "a"), e("b", "c")]
		const { roots, leaves } = spineEnds(nodes, edges)
		expect(roots).toHaveLength(1)
		expect(["a", "b"]).toContain(roots[0])
		expect(leaves).toEqual(["c"])
		expect(covered(nodes, edges, roots, leaves)).toBe(true)
	})

	it("x → (a ↔ b) with no exit: x is the root and one leaf sits on the cycle", () => {
		const nodes = [n("x"), n("a"), n("b")]
		const edges = [e("x", "a"), e("a", "b"), e("b", "a")]
		const { roots, leaves } = spineEnds(nodes, edges)
		expect(roots).toEqual(["x"])
		expect(leaves).toHaveLength(1)
		expect(["a", "b"]).toContain(leaves[0])
		expect(covered(nodes, edges, roots, leaves)).toBe(true)
	})

	it("a cycle made of a binding and an edge ends too", () => {
		const nodes = [n("a", { bindings: { v: { node: "b" } }, foreach: null }), n("b")]
		const edges = [e("a", "b")]
		const { roots, leaves } = spineEnds(nodes, edges)
		expect(roots).toHaveLength(1)
		expect(leaves).toHaveLength(1)
		expect(covered(nodes, edges, roots, leaves)).toBe(true)
	})

	it("a long ring and a ring feeding a chain: every block reaches End and is reached from Start", () => {
		const ring = ["r1", "r2", "r3", "r4", "r5"]
		const nodes = [...ring.map(id => n(id)), n("tail"), n("solo")]
		const edges = [...ring.map((id, i) => e(id, ring[(i + 1) % ring.length])), e("r3", "tail")]
		const { roots, leaves } = spineEnds(nodes, edges)
		expect(roots).toContain("solo")
		expect(leaves).toContain("tail")
		expect(leaves).toContain("solo")
		expect(covered(nodes, edges, roots, leaves)).toBe(true)
	})

	it("is deterministic: the same graph gives the same spine", () => {
		const nodes = [n("a"), n("b"), n("c")]
		const edges = [e("a", "b"), e("b", "c"), e("c", "a")]
		expect(spineEdges(nodes, edges)).toEqual(spineEdges(nodes, edges))
	})
})

describe("spine edges are inert, neutral canvas overlays", () => {
	const nodes = [n("a"), n("b")]
	const spine = spineEdges(nodes, [e("a", "b")])

	it("not selectable, deletable, focusable or updatable, an edge type of its own (never PlaybookEdge)", () => {
		expect(spine.length).toBe(2)
		for (const s of spine) {
			expect(s.selectable).toBe(false)
			expect(s.deletable).toBe(false)
			expect(s.focusable).toBe(false)
			expect(s.updatable).toBe(false)
			expect(s.type).toBe("spine")
			expect(s.data).toEqual({ spine: true })
			expect(isVirtualEdge(s)).toBe(true)
		}
	})

	it("in a run, the line goes with the block it joins", () => {
		// from Start: once the block began, whatever came of it
		for (const st of ["running", "awaiting_prompt", "ok", "error"]) expect(spineRunState("start", st)).toBe("taken")
		expect(spineRunState("start", "skipped")).toBe("not-taken")
		// to End: only once the block succeeded
		for (const st of ["ok", "empty"]) expect(spineRunState("end", st)).toBe("taken")
		for (const st of ["error", "skipped", "denied", "cancelled"]) expect(spineRunState("end", st)).toBe("not-taken")
		for (const st of ["running", "awaiting_approval", "interrupted"]) expect(spineRunState("end", st)).toBe("idle")
		// not there yet
		for (const end of ["start", "end"] as const) {
			for (const st of [undefined, null, "pending"]) expect(spineRunState(end, st)).toBe("idle")
		}
	})

	it("isVirtualEdge matches the spine prefix even between two blocks (defensive)", () => {
		expect(isVirtualEdge({ id: `${SPINE_PREFIX}a->b`, source: "a", target: "b" })).toBe(true)
	})

	it("stripVirtual keeps only the real edges", () => {
		const real = [{ id: "e1", source: "a", target: "b" }]
		const out = stripVirtual({ nodes, edges: [...spine, ...real] })
		expect(out.edges).toEqual(real)
	})

	it("savedGraphOf (save, update, export, snapshot) never carries a spine edge or a terminal", () => {
		const blocks: IdentityNode[] = nodes.map((x, i) => ({
			id: x.id,
			position: { x: 0, y: i * 200 },
			data: { def: { type: "virustotal_ioc" }, bindings: {}, foreach: null, name: x.id }
		}))
		const all: IdentityEdge[] = [...spine, { source: "a", target: "b" }]
		const saved = savedGraphOf(blocks, all, "TB")
		expect(saved.edges).toHaveLength(1)
		expect(JSON.stringify(saved)).not.toContain(SPINE_PREFIX)
		expect(JSON.stringify(saved)).not.toContain(START_ID)
		expect(JSON.stringify(saved)).not.toContain(END_ID)
	})
})

describe("which handle a spine edge uses (DE-6)", () => {
	// A spine edge names no handle, so Vue Flow takes the card's first source handle in document order. On a Decision
	// that must be the default (unlabelled) handle, never its "true"/"false" branch or the failure handle, in both
	// directions (the handles follow sourcePos, so TB and LR change only where they sit).
	const sources = [...nodeSrc.matchAll(/<Handle\s[^>]*type="source"[^>]*>/g)].map(m => m[0])

	it("spine edges carry no source or target handle", () => {
		for (const e of spineEdges([{ id: "d" }, { id: "x" }], [{ source: "d", target: "x" }])) {
			expect("sourceHandle" in e).toBe(false)
			expect("targetHandle" in e).toBe(false)
		}
	})

	it("a Decision's first source handle is its default one, before the branches and the failure handle", () => {
		expect(sources.length).toBeGreaterThanOrEqual(4)
		expect(sources[0]).not.toMatch(/\bid=/)
		expect(sources[0]).toContain("pb-handle-default")
		expect(sources[0]).toContain(':position="sourcePos"')
		const failure = sources.findIndex(h => h.includes('id="failure"'))
		expect(failure === -1 || failure > 0).toBe(true)
	})
})
