/**
 * CF-7 (fix first): a failure edge must stay a failure edge through every path an edge travels. Before the fix,
 * normalizeBranch / edgePayload turned "failure" into null, so re-saving a graph silently made it a plain edge. One
 * graph holding a Decision's true and false edges, a failure edge and a plain edge goes through the save/export
 * serializer, a JSON load re-branded as the builder brands it, the launch/validate payload, undo/redo snapshots,
 * copy/paste and auto-layout, and keeps `branch: "failure"` at every step.
 */
import type { IdentityEdge, IdentityNode } from "../playbookIdentity"
import { describe, expect, it } from "vitest"
import { edgePayload, normalizeBranch } from "../edgeRouting"
import { cloneGraph, restoreGraph } from "../history"
import { arrange } from "../layout"
import { buildClipboard, remapClipboard } from "../paste"
import { graphSnapshot, savedGraphOf } from "../playbookIdentity"
import { nodeFingerprint } from "../validationIssues"

function node(id: string, type: string, x: number, bindings: Record<string, unknown> = {}): IdentityNode {
	return { id, position: { x, y: 0 }, data: { def: { type, inputs: [], can_fail: type !== "join" }, bindings, foreach: null, name: id } }
}

const NODES: IdentityNode[] = [
	node("src", "virustotal_ip", 0),
	node("dec", "decision", 100, { value: { node: "src", path: "block_status" }, operator: "equals", compare: "failed" }),
	node("yes", "format", 200),
	node("no", "format", 300),
	node("handler", "format", 400, { value1: { node: "src", path: "block_error" } }),
	node("next", "format", 500)
]
const EDGES: IdentityEdge[] = [
	{ source: "src", target: "dec" },
	{ source: "dec", target: "yes", branch: "true" },
	{ source: "dec", target: "no", branch: "false" },
	{ source: "src", target: "handler", branch: "failure" },
	{ source: "handler", target: "next" }
]
const EXPECTED = [
	{ source: "src", target: "dec", branch: null },
	{ source: "dec", target: "yes", branch: "true" },
	{ source: "dec", target: "no", branch: "false" },
	{ source: "src", target: "handler", branch: "failure" },
	{ source: "handler", target: "next", branch: null }
]

/** What the builder's brandEdge keeps of a loaded edge: its ends and its normalised branch. */
function rebrand(edges: readonly { source: string; target: string; branch?: string | null }[]): IdentityEdge[] {
	return edges.map(e => ({ source: e.source, target: e.target, branch: normalizeBranch(e.branch) }))
}

describe("a failure edge round-trips (CF-7)", () => {
	it("save / export: savedGraphOf keeps branch 'failure', and the snapshot is stable on re-serialise", () => {
		const saved = savedGraphOf(NODES, EDGES, "TB")
		expect(saved.edges).toEqual(EXPECTED)
		const snap = graphSnapshot(NODES, EDGES, "TB")
		expect(snap).toContain('"branch":"failure"')
		expect(graphSnapshot(NODES, rebrand(saved.edges), "TB")).toBe(snap)
	})

	it("load / import: a JSON file parsed back and re-branded keeps the failure edge", () => {
		const file = JSON.parse(JSON.stringify(savedGraphOf(NODES, EDGES, "TB"))) as { edges: { source: string; target: string; branch: string | null }[] }
		const loaded = rebrand(file.edges)
		expect(loaded.find(e => e.target === "handler")?.branch).toBe("failure")
		expect(savedGraphOf(NODES, loaded, "TB").edges).toEqual(EXPECTED)
	})

	it("launch / validate: the payload keeps it, with only {source, target, branch}", () => {
		const payload = EDGES.map(edgePayload)
		expect(payload).toEqual(EXPECTED)
		for (const p of payload) expect(Object.keys(p).sort()).toEqual(["branch", "source", "target"])
	})

	it("undo / redo: a snapshot restored keeps it", () => {
		const nodes = NODES.map(n => ({
			id: n.id,
			position: n.position,
			data: { def: { type: n.data.def.type }, bindings: { ...n.data.bindings }, params: {}, foreach: null, name: n.data.name ?? null }
		}))
		const snap = cloneGraph(nodes, EDGES, "TB")
		expect(snap.edges.find(e => e.target === "handler")?.branch).toBe("failure")
		const defs = Object.fromEntries(NODES.map(n => [n.data.def.type, n.data.def]))
		const restored = restoreGraph(JSON.parse(JSON.stringify(snap)), defs)
		expect(rebrand(restored.edges).map(edgePayload)).toEqual(EXPECTED)
	})

	it("copy / paste: the remapped failure edge stays a failure edge between the new ids", () => {
		const clipNodes = NODES.map(n => ({
			id: n.id,
			type: n.data.def.type,
			position: n.position,
			bindings: n.data.bindings as Record<string, unknown>,
			foreach: null,
			params: {},
			name: n.data.name ?? null,
			notes: null
		}))
		const clipEdges = EDGES.map(e => ({ source: e.source, target: e.target, branch: e.branch ?? null }))
		const clip = buildClipboard(clipNodes, clipEdges, ["src", "handler"], "c1")
		let i = 0
		const pasted = remapClipboard(clip, { existingIds: new Set(), newId: () => `p${++i}`, taken: new Set(), at: { x: 0, y: 0 }, canvas: "c1" })
		expect(pasted.edges).toEqual([{ source: "p1", target: "p2", branch: "failure" }])
		expect(rebrand(pasted.edges).map(edgePayload)).toEqual([{ source: "p1", target: "p2", branch: "failure" }])
	})

	it("auto-layout: arrange places every block and never touches an edge's branch", () => {
		const before = JSON.stringify(EDGES)
		const { positions, maxRank } = arrange(NODES, EDGES)
		expect(Object.keys(positions).sort()).toEqual(NODES.map(n => n.id).sort())
		// the failure edge counts as a dependency: the handler runs after its source
		expect(maxRank).toBeGreaterThan(0)
		expect(JSON.stringify(EDGES)).toBe(before)
		expect(savedGraphOf(NODES, EDGES, "TB").edges).toEqual(EXPECTED)
	})

	it("the structural fingerprint tells a failure edge from a plain one (a server issue goes stale when it changes)", () => {
		const src = NODES[0]
		const plain = EDGES.map(e => (e.branch === "failure" ? { source: e.source, target: e.target } : e))
		expect(nodeFingerprint(src, EDGES)).not.toBe(nodeFingerprint(src, plain))
	})
})
