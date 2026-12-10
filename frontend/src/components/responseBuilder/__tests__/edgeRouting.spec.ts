/**
 * Edge routing (D11): the branch a new edge carries, which connections are refused, and how an edge is
 * rewired when a block is inserted on it — all pure. This is the verify-required proof of acceptance 3
 * (a handle drag sets the branch), acceptance 5 (upstream connections refused) and acceptance 6 (a graph
 * built with "+"/drags carries the same {source,target,branch} as one built with the Branches dropdown).
 */
import { describe, expect, it } from "vitest"
import { BLOCK_MENU_ROWS, menuRowAvailability } from "../blockMenu"
import { branchFor, connectionRefusal, edgePayload, FAILURE_BRANCH, isValidConnection, normalizeBranch, rewireThroughNode } from "../edgeRouting"
import { END_ID, START_ID } from "../graphView"

interface E {
	source: string
	target: string
	branch?: string
	sourceHandle?: string
}

describe("branchFor", () => {
	it("returns the matching source handle, whatever is already used", () => {
		expect(branchFor("d", "true", [], true)).toBe("true")
		expect(branchFor("d", "false", [], true)).toBe("false")
		// a handle drag wins even when that branch is already taken (the edge still lands on its handle)
		expect(branchFor("d", "true", [{ source: "d", target: "a", branch: "true" }], true)).toBe("true")
	})

	it("takes the next unused branch when there is no source handle (the + default)", () => {
		expect(branchFor("d", null, [], true)).toBe("true")
		expect(branchFor("d", null, [{ source: "d", target: "a", branch: "true" }], true)).toBe("false")
		expect(
			branchFor("d", null, [{ source: "d", target: "a", branch: "true" }, { source: "d", target: "b", branch: "false" }], true)
		).toBeUndefined()
	})

	it("is undefined for a non-decision source even when a handle is passed", () => {
		expect(branchFor("n", "true", [], false)).toBeUndefined()
		expect(branchFor("n", null, [], false)).toBeUndefined()
	})

	it("ignores an unknown source handle and falls back to the next-unused rule", () => {
		expect(branchFor("d", "whatever", [], true)).toBe("true")
	})
})

describe("acceptance 6: + / handle-drag parity with the Branches dropdown", () => {
	// The Branches dropdown sets edge.branch directly to "true"/"false" (setEdgeBranch). Two + adds on a
	// Decision produce the same branch values through branchFor, so the {source,target,branch} the backend
	// sees is identical whichever way the graph was built.
	it("two + adds under a Decision carry true then false, matching the dropdown", () => {
		const edges: E[] = []
		// first + add (no handle): next-unused → true
		const b1 = branchFor("d", null, edges, true)
		edges.push({ source: "d", target: "a", branch: b1 })
		// second + add: next-unused → false
		const b2 = branchFor("d", null, edges, true)
		edges.push({ source: "d", target: "b", branch: b2 })

		const built = edges.map(e => ({ source: e.source, target: e.target, branch: e.branch || null }))
		// what the dropdown ("if TRUE" / "if FALSE") would store for the same two edges
		const dropdown = [
			{ source: "d", target: "a", branch: "true" },
			{ source: "d", target: "b", branch: "false" }
		]
		expect(built).toEqual(dropdown)
	})

	it("a drag from the True handle and one from the False handle match the dropdown regardless of order", () => {
		const edges: E[] = []
		// drag from the False handle first
		edges.push({ source: "d", target: "b", branch: branchFor("d", "false", edges, true) })
		// then a drag from the True handle
		edges.push({ source: "d", target: "a", branch: branchFor("d", "true", edges, true) })
		const byTarget = Object.fromEntries(edges.map(e => [e.target, e.branch]))
		expect(byTarget).toEqual({ a: "true", b: "false" })
	})
})

describe("connectionRefusal", () => {
	it("refuses a self-loop", () => {
		expect(connectionRefusal("a", "a", [])).toBe("A block can't connect to itself.")
	})
	it("refuses an edge into Start and out of End", () => {
		expect(connectionRefusal("a", START_ID, [])).toBe("Nothing connects into Start.")
		expect(connectionRefusal(END_ID, "a", [])).toBe("Nothing runs after End.")
	})
	it("refuses a connection that would loop the flow back on itself", () => {
		const edges: E[] = [{ source: "a", target: "b" }, { source: "b", target: "c" }]
		// c → a would close the cycle a→b→c→a
		expect(connectionRefusal("c", "a", edges)).toBe("That would loop the response back on itself.")
	})
	it("allows a plain forward connection", () => {
		expect(connectionRefusal("a", "b", [{ source: "a", target: "b2" }])).toBeNull()
		expect(connectionRefusal("b", "c", [{ source: "a", target: "b" }])).toBeNull()
	})
	it("isValidConnection is the inverse of the refusal", () => {
		expect(isValidConnection("a", "b", [])).toBe(true)
		expect(isValidConnection("a", "a", [])).toBe(false)
		expect(isValidConnection(END_ID, "a", [])).toBe(false)
		expect(isValidConnection("c", "a", [{ source: "a", target: "b" }, { source: "b", target: "c" }])).toBe(false)
	})
})

describe("rewireThroughNode", () => {
	it("inherits a branch edge's branch and source handle on the upstream half, plain on the downstream half", () => {
		const [a, b] = rewireThroughNode({ source: "A", target: "B", branch: "true", sourceHandle: "true" }, "mid")
		expect(a).toEqual({ source: "A", target: "mid", branch: "true", sourceHandle: "true" })
		expect(b).toEqual({ source: "mid", target: "B" })
	})
	it("leaves a plain edge plain on both halves", () => {
		const [a, b] = rewireThroughNode({ source: "A", target: "B" }, "mid")
		expect(a).toEqual({ source: "A", target: "mid", branch: undefined, sourceHandle: undefined })
		expect(b).toEqual({ source: "mid", target: "B" })
	})
})

describe("normalizeBranch", () => {
	it("keeps only true/false; everything else is a plain edge (undefined)", () => {
		expect(normalizeBranch("true")).toBe("true")
		expect(normalizeBranch("false")).toBe("false")
		expect(normalizeBranch(undefined)).toBeUndefined()
		expect(normalizeBranch(null)).toBeUndefined()
		expect(normalizeBranch("")).toBeUndefined()
		expect(normalizeBranch("TRUE")).toBeUndefined()
		expect(normalizeBranch("yes")).toBeUndefined()
	})
})

describe("edgePayload: the only fields the backend sees", () => {
	// brandEdge (useBuilder) adds canvas-only fields; the launch/save payload is edges.value.map(edgePayload),
	// so this is the security guarantee that type/sourceHandle/markerEnd/data can never reach the backend.
	it("projects a branded edge to exactly {source,target,branch}, dropping every canvas field", () => {
		const branded = {
			id: "e1",
			source: "d",
			target: "a",
			branch: "true",
			type: "playbook",
			sourceHandle: "true",
			markerEnd: "arrowclosed",
			data: { branch: "true" }
		}
		expect(edgePayload(branded)).toEqual({ source: "d", target: "a", branch: "true" })
		expect(Object.keys(edgePayload(branded))).toEqual(["source", "target", "branch"])
	})

	it("maps a plain edge's branch to null", () => {
		expect(edgePayload({ source: "a", target: "b" })).toEqual({ source: "a", target: "b", branch: null })
		expect(edgePayload({ source: "a", target: "b", branch: undefined })).toEqual({ source: "a", target: "b", branch: null })
	})

	it("drops a non-true/false branch to null (a stray value never leaks as a sourceHandle)", () => {
		expect(edgePayload({ source: "a", target: "b", branch: "weird", sourceHandle: "weird" }).branch).toBeNull()
	})
})

describe("acceptance 6: a +/handle-drag graph serialises exactly like a dropdown-built one", () => {
	// Build a Decision's two outgoing edges the "+"/handle-drag way (branchFor), carrying the canvas fields a
	// branded edge holds, then project with edgePayload — the launch/save mapping. The payload must be byte-for-
	// byte what the Branches dropdown (branch set directly) projects, and carry none of the canvas fields.
	function branded(id: string, source: string, target: string, branch: string | undefined) {
		const br = normalizeBranch(branch)
		return { id, source, target, branch: br, type: "playbook", sourceHandle: br, markerEnd: "arrowclosed", data: { branch: br } }
	}

	it("two + adds under a Decision project to the same {source,target,branch} as the dropdown", () => {
		const edges: { source: string; target: string; branch?: string }[] = []
		edges.push(branded("e1", "d", "a", branchFor("d", null, edges, true))) // first + → true
		edges.push(branded("e2", "d", "b", branchFor("d", null, edges, true))) // second + → false
		const built = edges.map(edgePayload)
		const dropdown = [
			{ source: "d", target: "a", branch: "true" },
			{ source: "d", target: "b", branch: "false" }
		]
		expect(built).toEqual(dropdown)
		// none of brandEdge's canvas fields survived the projection
		for (const e of built) expect(Object.keys(e)).toEqual(["source", "target", "branch"])
	})

	it("a True-handle drag and a False-handle drag project to the branch, order-independent", () => {
		const edges: { source: string; target: string; branch?: string }[] = []
		edges.push(branded("e1", "d", "b", branchFor("d", "false", edges, true)))
		edges.push(branded("e2", "d", "a", branchFor("d", "true", edges, true)))
		const byTarget = Object.fromEntries(edges.map(edgePayload).map(e => [e.target, e.branch]))
		expect(byTarget).toEqual({ a: "true", b: "false" })
	})
})

describe("insert on an edge: routing through the payload (acceptance 4)", () => {
	// insertNodeOnEdge (useBuilder) removes the old edge and pushes brandEdge(rewireThroughNode(...)). Here the
	// pure core — rewireThroughNode then edgePayload — proves a spliced branch edge keeps its branch upstream
	// and a plain edge downstream, which is what the backend will run.
	it("a branch edge spliced keeps its branch on A→new and plain on new→B", () => {
		const [a, b] = rewireThroughNode({ source: "A", target: "B", branch: "true", sourceHandle: "true" }, "mid")
		expect(edgePayload(a)).toEqual({ source: "A", target: "mid", branch: "true" })
		expect(edgePayload(b)).toEqual({ source: "mid", target: "B", branch: null })
	})
	it("a plain edge spliced is plain on both halves", () => {
		const [a, b] = rewireThroughNode({ source: "A", target: "B" }, "mid")
		expect(edgePayload(a).branch).toBeNull()
		expect(edgePayload(b).branch).toBeNull()
	})
})

describe("block menu structure", () => {
	it("every type row names a node:<type> the catalogue can carry; key caps are 1·2·4·5·6·7·8", () => {
		const topKeys = BLOCK_MENU_ROWS.map(r => r.key)
		expect(topKeys).toEqual(["1", "2", "4", "5", "6", "7", "8"])
		const types = BLOCK_MENU_ROWS.flatMap(r => (r.kind === "type" ? [r.nodeType] : r.children?.map(c => c.nodeType) ?? []))
		expect(types).toEqual(["extract", "merge", "join", "filter", "decision", "format", "prompt"])
		// Action and Playbook are picker rows (no node:<type> entry)
		expect(BLOCK_MENU_ROWS.filter(r => r.kind === "picker").map(r => r.scope)).toEqual(["copilot_action", "subplaybook"])
	})

	it("menuRowAvailability marks a row present or absent by its node:<type> key", () => {
		const present = new Map<string, unknown>([
			["node:extract", {}],
			["node:merge", {}],
			["node:join", {}],
			["node:filter", {}],
			["node:decision", {}],
			["node:format", {}],
			["node:prompt", {}]
		])
		const all = menuRowAvailability(present)
		expect(all.decision).toBe(true)
		expect(all.extract).toBe(true)
		// an older backend without the join node drops that row
		present.delete("node:join")
		expect(menuRowAvailability(present).join).toBe(false)
	})
})

// --- CF-7: "on failure" edges keep their branch through every edge path ---------------------------------------
describe("the failure branch (CF-7)", () => {
	it("normalizeBranch keeps exactly 'failure' beside true/false", () => {
		expect(normalizeBranch("failure")).toBe("failure")
		expect(normalizeBranch("true")).toBe("true")
		expect(normalizeBranch("false")).toBe("false")
		for (const bad of ["FAILURE", "Failure", "maybe", "", null, undefined]) expect(normalizeBranch(bad)).toBeUndefined()
	})

	it("edgePayload keeps 'failure', with exactly the three backend keys", () => {
		const payload = edgePayload({ source: "a", target: "b", branch: "failure", sourceHandle: "failure" })
		expect(payload).toEqual({ source: "a", target: "b", branch: "failure" })
		expect(Object.keys(payload).sort()).toEqual(["branch", "source", "target"])
		expect(edgePayload({ source: "a", target: "b", branch: "maybe" }).branch).toBeNull()
	})

	it("branchFor makes a failure edge from the failure handle only when the source can fail", () => {
		expect(branchFor("src", "failure", [], false, true)).toBe("failure")
		expect(branchFor("dec", "failure", [], true, true)).toBe("failure")
		// a Join (can't fail): never a failure edge, and never one borrowed as true/false
		expect(branchFor("join", "failure", [], false, false)).toBeUndefined()
		expect(branchFor("dec", "failure", [], true, false)).toBeUndefined()
		// the default argument is "can't fail"
		expect(branchFor("src", "failure", [], false)).toBeUndefined()
		// the + default on a Decision is unchanged by an existing failure edge
		expect(branchFor("dec", null, [{ source: "dec", target: "h", branch: "failure" }], true, true)).toBe("true")
	})

	it("rewireThroughNode keeps the failure branch and its handle on A→new; new→B is plain", () => {
		const [a, b] = rewireThroughNode({ source: "A", target: "B", branch: "failure", sourceHandle: "failure" }, "N")
		expect(a).toEqual({ source: "A", target: "N", branch: "failure", sourceHandle: "failure" })
		expect(b).toEqual({ source: "N", target: "B" })
	})

	it("the failure label is the backend's FAILURE_BRANCH", () => {
		expect(FAILURE_BRANCH).toBe("failure")
	})
})
