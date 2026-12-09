/**
 * D18 playbook identity (pure): the one saved-graph serializer `savedGraphOf`, the dirty snapshot it feeds,
 * and `playbookIssues`. Load-bearing: the serializer emits exactly the save payload (so a freshly loaded
 * playbook never reads dirty), rounds positions to integers (so Vue Flow's sub-pixel write-back never flips
 * the flag), and every real edit changes the snapshot string while metadata outside the graph does not.
 */
import type { IdentityEdge, IdentityNode } from "../playbookIdentity"
import { describe, expect, it } from "vitest"
import { builderSnapshot, graphSnapshot, identitySnapshot, isSavedNonTemplate, playbookIssues, savedGraphOf, savedSnapshot, sourceLabel } from "../playbookIdentity"

function node(id: string, over: Partial<IdentityNode["data"]> = {}, position = { x: 10, y: 20 }): IdentityNode {
	return {
		id,
		position,
		data: { def: { type: "virustotal_ioc", inputs: [] }, bindings: {}, foreach: null, name: id, notes: undefined, ...over }
	}
}

describe("savedGraphOf (the one serializer)", () => {
	it("emits exactly the save-payload shape and strips Start/End", () => {
		const nodes: IdentityNode[] = [
			node("a", { def: { type: "virustotal_ioc", inputs: [] }, bindings: { ioc: { entity: "ip" } }, name: "vt", notes: "note" }, { x: 1.4, y: 2.6 }),
			node("__start__", {}, { x: 0, y: 0 })
		]
		const edges: IdentityEdge[] = [
			{ source: "a", target: "b", branch: "true" },
			{ source: "__start__", target: "a" }
		]
		const g = savedGraphOf(nodes, edges, "TB")
		expect(g.nodes).toEqual([
			{ id: "a", type: "virustotal_ioc", position: { x: 1, y: 3 }, inputs: { ioc: { entity: "ip" } }, foreach: null, name: "vt", notes: "note" }
		])
		expect(g.edges).toEqual([{ source: "a", target: "b", branch: "true" }])
		expect(g.meta).toEqual({ layout: { direction: "TB" } })
	})

	it("rounds positions to integers and serializes byte-equal for an identical graph", () => {
		const a = () => [node("x", {}, { x: 5.2, y: 9.8 })]
		expect(JSON.stringify(savedGraphOf(a(), [], "TB"))).toBe(JSON.stringify(savedGraphOf(a(), [], "TB")))
		expect(savedGraphOf(a(), [], "TB").nodes[0].position).toEqual({ x: 5, y: 10 })
	})
})

describe("graphSnapshot (the dirty flag's bytes)", () => {
	const base: IdentityNode[] = [node("a", { bindings: { one: "1", two: "2" }, name: "A", notes: "n", foreach: null }, { x: 10, y: 20 })]
	const edges: IdentityEdge[] = [{ source: "a", target: "b" }]

	it("is stable: the same canvas (and sub-pixel jitter) stays equal — load then no edit is not dirty", () => {
		expect(graphSnapshot(base, edges, "TB")).toBe(graphSnapshot(base, edges, "TB"))
		const jittered: IdentityNode[] = [node("a", { bindings: { one: "1", two: "2" }, name: "A", notes: "n", foreach: null }, { x: 10.4, y: 19.6 })]
		expect(graphSnapshot(jittered, edges, "TB")).toBe(graphSnapshot(base, edges, "TB"))
	})

	it("flips on every real edit", () => {
		const b = graphSnapshot(base, edges, "TB")
		// reorder a binding
		const reordered: IdentityNode[] = [node("a", { bindings: { two: "2", one: "1" }, name: "A", notes: "n", foreach: null }, { x: 10, y: 20 })]
		expect(graphSnapshot(reordered, edges, "TB")).not.toBe(b)
		// move a node a whole pixel
		const moved: IdentityNode[] = [node("a", { bindings: { one: "1", two: "2" }, name: "A", notes: "n", foreach: null }, { x: 11, y: 20 })]
		expect(graphSnapshot(moved, edges, "TB")).not.toBe(b)
		// rename
		const renamed: IdentityNode[] = [node("a", { bindings: { one: "1", two: "2" }, name: "B", notes: "n", foreach: null }, { x: 10, y: 20 })]
		expect(graphSnapshot(renamed, edges, "TB")).not.toBe(b)
		// notes
		const noted: IdentityNode[] = [node("a", { bindings: { one: "1", two: "2" }, name: "A", notes: "m", foreach: null }, { x: 10, y: 20 })]
		expect(graphSnapshot(noted, edges, "TB")).not.toBe(b)
		// for-each
		const fe: IdentityNode[] = [node("a", { bindings: { one: "1", two: "2" }, name: "A", notes: "n", foreach: { node: "z", path: "items" } }, { x: 10, y: 20 })]
		expect(graphSnapshot(fe, edges, "TB")).not.toBe(b)
		// direction
		expect(graphSnapshot(base, edges, "LR")).not.toBe(b)
	})
})

describe("identitySnapshot and builderSnapshot (the dirty flag folds in the playbook identity)", () => {
	it("identitySnapshot normalizes name/description like a save and flips on any identity edit", () => {
		const base = identitySnapshot("Triage", "does triage", ["a"], null)
		// trailing whitespace on name/description is stripped (a save sends the trimmed value)
		expect(identitySnapshot("Triage ", " does triage ", ["a"], null)).toBe(base)
		// "" scope is Shared, same as null
		expect(identitySnapshot("Triage", "does triage", ["a"], "")).toBe(base)
		// every identity field flips it
		expect(identitySnapshot("Renamed", "does triage", ["a"], null)).not.toBe(base)
		expect(identitySnapshot("Triage", "changed", ["a"], null)).not.toBe(base)
		expect(identitySnapshot("Triage", "does triage", ["a", "b"], null)).not.toBe(base)
		expect(identitySnapshot("Triage", "does triage", ["a"], "acme")).not.toBe(base)
	})

	it("builderSnapshot is dirty on a rename-only change even when the graph is identical", () => {
		const nodes: IdentityNode[] = [node("a", { bindings: { ioc: { entity: "ip" } }, name: "vt" })]
		const edges: IdentityEdge[] = []
		const clean = { name: "Triage", description: "", tags: [] as string[], scope: null }
		const base = builderSnapshot(nodes, edges, "TB", clean)
		// same graph, no identity change: not dirty
		expect(builderSnapshot(nodes, edges, "TB", clean)).toBe(base)
		// same graph, renamed only: dirty (the headline D18 edit the graph-only snapshot missed)
		expect(builderSnapshot(nodes, edges, "TB", { ...clean, name: "Renamed" })).not.toBe(base)
		// same graph, scope narrowed only: dirty
		expect(builderSnapshot(nodes, edges, "TB", { ...clean, scope: "acme" })).not.toBe(base)
		// a graph edit still flips it (the graph half is unchanged behaviour)
		const moved: IdentityNode[] = [node("a", { bindings: { ioc: { entity: "ip" } }, name: "vt" }, { x: 99, y: 99 })]
		expect(builderSnapshot(moved, edges, "TB", clean)).not.toBe(base)
	})

	it("builderSnapshot still carries the graph snapshot (so a graph edit alone is dirty)", () => {
		const identity = { name: "x", description: "", tags: [] as string[], scope: null }
		const a: IdentityNode[] = [node("a", { bindings: { one: "1" }, name: "A" })]
		const b: IdentityNode[] = [node("a", { bindings: { one: "2" }, name: "A" })]
		expect(builderSnapshot(a, [], "TB", identity)).toContain(graphSnapshot(a, [], "TB"))
		expect(builderSnapshot(a, [], "TB", identity)).not.toBe(builderSnapshot(b, [], "TB", identity))
	})
})

describe("playbookIssues", () => {
	it("flags a required input bound to nothing, a Decision with no branch, and nothing on a wired graph", () => {
		const act: IdentityNode = node("n1", {
			def: { type: "copilot_action", inputs: [{ name: "action", label: "Action", required: true }] },
			bindings: { action: "" },
			name: "act"
		})
		expect(playbookIssues([act], [])).toEqual([{ nodeId: "n1", name: "act", kind: "missing-input", detail: "Action", input: "action" }])

		const bound: IdentityNode = { ...act, data: { ...act.data, bindings: { action: "WIN-BLOCK" } } }
		expect(playbookIssues([bound], [])).toEqual([])

		const dec: IdentityNode = node("d1", { def: { type: "decision", inputs: [] }, name: "dec" })
		expect(playbookIssues([dec], [])).toEqual([{ nodeId: "d1", name: "dec", kind: "no-branch", detail: "No True / False branch" }])
		expect(playbookIssues([dec], [{ source: "d1", target: "x", branch: "true" }])).toEqual([])
	})
})

describe("identity helpers", () => {
	it("isSavedNonTemplate is true only for a saved playbook with an id", () => {
		expect(isSavedNonTemplate("saved", "5")).toBe(true)
		expect(isSavedNonTemplate("saved", null)).toBe(false)
		expect(isSavedNonTemplate("template", "template:x")).toBe(false)
		expect(isSavedNonTemplate("new", null)).toBe(false)
		expect(isSavedNonTemplate("run", null)).toBe(false)
	})

	it("sourceLabel names each source", () => {
		expect(sourceLabel("new")).toBe("New")
		expect(sourceLabel("template")).toBe("Template")
		expect(sourceLabel("saved")).toBe("Saved")
		expect(sourceLabel("run")).toBe("Run")
	})
})

// --- CF-7: the client copies of the failure-branch and block-result checks -----------------------------------
describe("playbookIssues: failure paths and block results (CF-7)", () => {
	const fmt = (id: string, over: Partial<IdentityNode["data"]> = {}) => node(id, { def: { type: "format", inputs: [], can_fail: true }, ...over })
	const join = (id: string) => node(id, { def: { type: "join", inputs: [], can_fail: false } })

	it("flags a failure edge out of a block that can't fail, with the server's text", () => {
		const issues = playbookIssues([join("j"), fmt("x")], [{ source: "j", target: "x", branch: "failure" }])
		expect(issues).toEqual([
			{
				nodeId: "j",
				name: "j",
				kind: "failure-not-allowed",
				detail: "A failure branch may only leave a block that can fail: not a Join, a Prompt or a Sub-playbook block (draw the failure path inside the sub-playbook)."
			}
		])
	})

	it("flags a source whose failure path and normal path meet, on the source", () => {
		const issues = playbookIssues([fmt("a"), fmt("b"), fmt("c")], [
			{ source: "a", target: "b" },
			{ source: "a", target: "c", branch: "failure" },
			{ source: "c", target: "b" }
		])
		expect(issues.map(i => [i.nodeId, i.kind])).toEqual([["a", "failure-conflict"]])
		expect(issues[0].detail).toContain("could never run. Join them with a Join to run after either.")
	})

	it("a Decision whose true edge and failure edge meet only at a Join is clean", () => {
		const dec = node("d", { def: { type: "decision", inputs: [], can_fail: true } })
		const issues = playbookIssues([dec, fmt("t"), fmt("f"), join("j")], [
			{ source: "d", target: "t", branch: "true" },
			{ source: "d", target: "f", branch: "failure" },
			{ source: "t", target: "j" },
			{ source: "f", target: "j" }
		])
		expect(issues).toEqual([])
	})

	it("a failure edge alone does not count as a Decision's branch", () => {
		const dec = node("d", { def: { type: "decision", inputs: [], can_fail: true } })
		expect(playbookIssues([dec, fmt("f")], [{ source: "d", target: "f", branch: "failure" }]).map(i => i.kind)).toEqual(["no-branch"])
	})

	it("flags a deeper block-result path on its input, a for-each over one with no input, and a sub-playbook's result", () => {
		const sub = node("s", { def: { type: "subplaybook", inputs: [], can_fail: false } })
		const reader = fmt("r", { bindings: { value1: { node: "a", path: "block_status.x" }, value2: { node: "s", path: "block_error" } } })
		const loop = fmt("l", { foreach: { node: "a", path: "block_error" } })
		const issues = playbookIssues([fmt("a"), sub, reader, loop], [])
		expect(issues).toEqual([
			{ nodeId: "r", name: "r", kind: "meta-path", detail: "A block result is read as block_status or block_error, and is never a for-each list.", input: "value1" },
			{ nodeId: "r", name: "r", kind: "meta-subplaybook", detail: "A sub-playbook has no single result; read block_status or block_error of a block inside it.", input: "value2" },
			{ nodeId: "l", name: "l", kind: "meta-path", detail: "A block result is read as block_status or block_error, and is never a for-each list." }
		])
	})

	it("reading block_status or block_error of an ordinary block is fine", () => {
		const reader = fmt("r", { bindings: { value1: { node: "a", path: "block_status" }, value2: { node: "a", path: "block_error" } } })
		expect(playbookIssues([fmt("a"), reader], [])).toEqual([])
	})
})

describe("savedSnapshot (RB-38: the baseline of the bytes a save sent)", () => {
	it("is builderSnapshot over a graph already serialized, and folds in the identity", () => {
		const nodes = [node("a", {}, { x: 10.4, y: 20.6 }), node("b")]
		const edges: IdentityEdge[] = [{ source: "a", target: "b" }]
		const id = { name: " Mine ", description: "", tags: ["x"], scope: "" }
		const key = graphSnapshot(nodes, edges, "TB")
		expect(savedSnapshot(key, id)).toBe(builderSnapshot(nodes, edges, "TB", id))
		expect(savedSnapshot(key, { ...id, scope: null })).toBe(savedSnapshot(key, id))
		expect(savedSnapshot(key, { ...id, name: "Other" })).not.toBe(savedSnapshot(key, id))
		expect(savedSnapshot(key, { ...id, tags: [] })).not.toBe(savedSnapshot(key, id))
	})
})
