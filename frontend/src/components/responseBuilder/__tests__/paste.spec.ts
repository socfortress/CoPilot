import type { Clipboard, ClipboardEdge, ClipboardNode } from "../paste"
/**
 * Copy / paste of blocks (D19), the pure core. buildClipboard keeps only the edges whose BOTH ends are selected
 * (a Decision and its two branch blocks keep their true/false edges; a branch out to an uncopied block is
 * dropped) and anchors on the selection's top-left. remapClipboard assigns fresh ids, rewires the branch edges
 * and every NodeRef / for-each to the copies, KEEPS a reference to a block still on the canvas, CLEARS a dangling
 * one (counting it), renumbers names with nextName seeded by the taken set (so a copy never collides with the
 * canvas), round-trips a CoPilot Action's name and parameters, and offsets positions so the anchor lands at the
 * cursor. The clipboard lives in memory and mirrors to localStorage; a throwing store falls back to memory.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { buildClipboard, clearClipboard, effectiveSelection, getClipboard, remapClipboard, resetClipboardMemory, setClipboard } from "../paste"

function cnode(id: string, type: string, over: Partial<ClipboardNode> = {}): ClipboardNode {
	return { id, type, position: { x: 0, y: 0 }, bindings: {}, foreach: null, params: {}, name: null, notes: null, ...over }
}

describe("buildClipboard", () => {
	it("keeps only internal edges and anchors on the selection's top-left", () => {
		const nodes: ClipboardNode[] = [
			cnode("a", "decision", { position: { x: 200, y: 100 }, name: "decision_1" }),
			cnode("b", "copilot_action", { position: { x: 100, y: 360 }, name: "true_branch_1" }),
			cnode("c", "copilot_action", { position: { x: 300, y: 360 }, name: "false_branch_1" }),
			cnode("d", "format", { position: { x: 900, y: 900 }, name: "outside_1" })
		]
		const edges: ClipboardEdge[] = [
			{ source: "a", target: "b", branch: "true" },
			{ source: "a", target: "c", branch: "false" },
			{ source: "a", target: "d", branch: null } // to an unselected block: dropped
		]
		const clip = buildClipboard(nodes, edges, ["a", "b", "c"])
		expect(clip.nodes.map(n => n.id).sort()).toEqual(["a", "b", "c"])
		expect(clip.edges).toEqual([
			{ source: "a", target: "b", branch: "true" },
			{ source: "a", target: "c", branch: "false" }
		])
		// top-left of (200,100), (100,360), (300,360)
		expect(clip.anchor).toEqual({ x: 100, y: 100 })
	})

	it("does not share binding references with the source nodes", () => {
		const src = cnode("a", "copilot_action", { bindings: { ip: { node: "x", path: "p" } } })
		const clip = buildClipboard([src], [], ["a"])
		;(src.bindings.ip as { path: string }).path = "mutated"
		expect((clip.nodes[0].bindings.ip as { path: string }).path).toBe("p")
	})
})

describe("remapClipboard", () => {
	function sampleClip(): Clipboard {
		return {
			nodes: [
				cnode("a", "decision", { position: { x: 100, y: 100 }, name: "decision_1" }),
				cnode("b", "copilot_action", {
					position: { x: 100, y: 360 },
					name: "isolate_1",
					bindings: {
						internal: { node: "a", path: "verdict" },
						keep: { node: "k", path: "p" },
						gone: { node: "z", path: "q" },
						action_name: "isolate_host",
						parameters: "{\"force\":1}"
					},
					params: { force: "1" },
					foreach: { node: "a", path: "items" }
				})
			],
			edges: [{ source: "a", target: "b", branch: "true" }],
			anchor: { x: 100, y: 100 },
			canvas: "canvas-1"
		}
	}

	it("remaps ids, rewires internal refs, keeps a live ref, clears a dangling one, renumbers and offsets", () => {
		let n = 0
		const newId = () => `n${++n}`
		const result = remapClipboard(sampleClip(), {
			existingIds: new Set(["k"]), // k is still on the canvas; z is gone
			newId,
			taken: new Set(["decision_1"]),
			at: { x: 500, y: 500 },
			canvas: "canvas-1" // pasted into the canvas it was copied from
		})
		const [a, b] = result.nodes
		expect(a.id).toBe("n1")
		expect(b.id).toBe("n2")
		// edge rewired to the copies, branch kept
		expect(result.edges).toEqual([{ source: "n1", target: "n2", branch: "true" }])
		// internal NodeRef re-pointed; live uncopied ref kept; dangling cleared
		expect(b.bindings.internal).toEqual({ node: "n1", path: "verdict" })
		expect(b.bindings.keep).toEqual({ node: "k", path: "p" })
		expect(b.bindings.gone).toBe("")
		expect(result.cleared).toBe(1)
		expect(result.clearedInputs).toEqual([{ block: "isolate_1", input: "gone" }])
		// for-each re-pointed to the copy
		expect(b.foreach).toEqual({ node: "n1", path: "items" })
		// names renumbered, never colliding with the canvas: decision_1 is taken so the copy is decision_2;
		// isolate_1 collides with nothing, so it keeps _1
		expect(a.name).toBe("decision_2")
		expect(b.name).toBe("isolate_1")
		// anchor lands at `at`, layout preserved (b is 260 below a)
		expect(a.position).toEqual({ x: 500, y: 500 })
		expect(b.position).toEqual({ x: 500, y: 760 })
	})

	it("round-trips a CoPilot Action's name and parameters", () => {
		const result = remapClipboard(sampleClip(), { existingIds: new Set(), newId: () => "x", taken: new Set(), at: { x: 0, y: 0 } })
		const b = result.nodes[1]
		expect(b.bindings.action_name).toBe("isolate_host")
		expect(b.bindings.parameters).toBe("{\"force\":1}")
		expect(b.params).toEqual({ force: "1" })
		expect(b.type).toBe("copilot_action")
	})

	it("clears a dangling for-each too", () => {
		const clip: Clipboard = {
			nodes: [cnode("b", "copilot_action", { foreach: { node: "missing", path: "items" } })],
			edges: [],
			anchor: { x: 0, y: 0 }
		}
		const result = remapClipboard(clip, { existingIds: new Set(), newId: () => "x", taken: new Set(), at: { x: 0, y: 0 } })
		expect(result.nodes[0].foreach).toBe(null)
		expect(result.cleared).toBe(1)
	})
})

describe("the clipboard store", () => {
	beforeEach(() => {
		resetClipboardMemory()
		try {
			globalThis.localStorage?.clear()
		} catch {
			// no store in this run
		}
	})
	afterEach(() => {
		vi.unstubAllGlobals()
		resetClipboardMemory()
	})

	const clip: Clipboard = { nodes: [cnode("a", "format", { name: "format_1" })], edges: [], anchor: { x: 5, y: 6 } }

	it("round-trips through localStorage when memory is cleared, under the user's own key", () => {
		setClipboard(clip, "alice")
		resetClipboardMemory()
		expect(getClipboard("alice")).toEqual(clip)
		expect(globalThis.localStorage.getItem("rb.clipboard.v1.alice")).not.toBe(null)
		expect(globalThis.localStorage.getItem("rb.clipboard.v1")).toBe(null)
	})

	it("falls back to the in-memory copy when the store throws", () => {
		const thrower = {
			getItem: () => {
				throw new Error("blocked")
			},
			setItem: () => {
				throw new Error("blocked")
			},
			removeItem: () => {
				throw new Error("blocked")
			}
		}
		vi.stubGlobal("localStorage", thrower)
		setClipboard(clip, "alice")
		expect(getClipboard("alice")).toEqual(clip) // served from memory
	})

	it("returns null when nothing has been copied", () => {
		resetClipboardMemory()
		try {
			globalThis.localStorage?.clear()
		} catch {
			// ignore
		}
		expect(getClipboard("alice")).toBe(null)
	})
})

describe("the clipboard belongs to the analyst who copied it", () => {
	beforeEach(() => {
		resetClipboardMemory()
		globalThis.localStorage?.clear()
	})
	afterEach(() => resetClipboardMemory())

	const clip: Clipboard = { nodes: [cnode("a", "velociraptor_command", { bindings: { command: "Get-Process", hostname: "acme-dc01" } })], edges: [], anchor: { x: 0, y: 0 } }

	it("another user on the same browser reads nothing, from memory or from storage", () => {
		setClipboard(clip, "alice")
		expect(getClipboard("bob")).toBe(null)
		resetClipboardMemory() // a reload
		expect(getClipboard("bob")).toBe(null)
		expect(getClipboard("alice")).toEqual(clip)
	})

	it("clearClipboard (run at logout) forgets the memory copy, the user's key and the old global key", () => {
		globalThis.localStorage.setItem("rb.clipboard.v1", JSON.stringify(clip))
		setClipboard(clip, "alice")
		clearClipboard("alice")
		expect(getClipboard("alice")).toBe(null)
		expect(globalThis.localStorage.getItem("rb.clipboard.v1.alice")).toBe(null)
		expect(globalThis.localStorage.getItem("rb.clipboard.v1")).toBe(null)
	})
})

describe("a paste into another canvas", () => {
	it("clears a reference to an uncopied block even when a block with the same id is there", () => {
		// template A's "cm" binds {node:"vt"}; template B also has a "vt" block
		const clip: Clipboard = {
			nodes: [cnode("cm", "format", { name: "format_1", bindings: { body: { node: "vt", path: "data" } }, foreach: { node: "vt", path: "items" } })],
			edges: [],
			anchor: { x: 0, y: 0 },
			canvas: "template-a"
		}
		const result = remapClipboard(clip, { existingIds: new Set(["vt"]), newId: () => "n1", taken: new Set(), at: { x: 0, y: 0 }, canvas: "template-b" })
		expect(result.nodes[0].bindings.body).toBe("")
		expect(result.nodes[0].foreach).toBe(null)
		expect(result.cleared).toBe(2)
		expect(result.clearedInputs).toEqual([
			{ block: "format_1", input: "body" },
			{ block: "format_1", input: "for each" }
		])
	})

	it("a clipboard without a canvas token never keeps an external reference", () => {
		const clip: Clipboard = { nodes: [cnode("cm", "format", { bindings: { body: { node: "vt", path: "" } } })], edges: [], anchor: { x: 0, y: 0 } }
		const result = remapClipboard(clip, { existingIds: new Set(["vt"]), newId: () => "n1", taken: new Set(), at: { x: 0, y: 0 } })
		expect(result.nodes[0].bindings.body).toBe("")
	})
})

describe("copying a Decision and its two branch blocks", () => {
	it("keeps the true and false edges and points the copies' bindings at the copied blocks under new names", () => {
		const nodes: ClipboardNode[] = [
			cnode("dec", "decision", { position: { x: 0, y: 0 }, name: "decision_1", bindings: { left: { node: "vt", path: "malicious" } } }),
			cnode("t", "copilot_action", { position: { x: -100, y: 200 }, name: "isolate_1", bindings: { reason: { node: "dec", path: "result" }, action_name: "isolate_host" }, params: { force: "1" } }),
			cnode("f", "format", { position: { x: 100, y: 200 }, name: "format_1", bindings: { body: { node: "dec", path: "result" } } }),
			cnode("vt", "virustotal", { position: { x: 0, y: -200 }, name: "virustotal_1" })
		]
		const edges: ClipboardEdge[] = [
			{ source: "vt", target: "dec", branch: null },
			{ source: "dec", target: "t", branch: "true" },
			{ source: "dec", target: "f", branch: "false" }
		]
		const clip = buildClipboard(nodes, edges, ["dec", "t", "f"], "canvas-1")
		let n = 0
		const result = remapClipboard(clip, {
			existingIds: new Set(nodes.map(x => x.id)),
			newId: () => `c${++n}`,
			taken: new Set(["decision_1", "isolate_1", "format_1", "virustotal_1"]),
			at: { x: 400, y: 400 },
			canvas: "canvas-1"
		})
		const byOld = Object.fromEntries(clip.nodes.map((c, i) => [c.id, result.nodes[i]]))
		expect(result.edges).toEqual([
			{ source: byOld.dec.id, target: byOld.t.id, branch: "true" },
			{ source: byOld.dec.id, target: byOld.f.id, branch: "false" }
		])
		expect(byOld.t.bindings.reason).toEqual({ node: byOld.dec.id, path: "result" })
		expect(byOld.f.bindings.body).toEqual({ node: byOld.dec.id, path: "result" })
		// the reference to the uncopied VirusTotal block, still on this canvas, is kept
		expect(byOld.dec.bindings.left).toEqual({ node: "vt", path: "malicious" })
		expect([byOld.dec.name, byOld.t.name, byOld.f.name]).toEqual(["decision_2", "isolate_2", "format_2"])
		// a CoPilot Action keeps its action and parameters
		expect(byOld.t.bindings.action_name).toBe("isolate_host")
		expect(byOld.t.params).toEqual({ force: "1" })
		expect(result.cleared).toBe(0)
	})
})

describe("effectiveSelection (what Delete and Ctrl+C act on)", () => {
	const terminal = (id: string) => id === "__start__" || id === "__end__"

	it("uses a multi-selection that holds the shown block", () => {
		expect(effectiveSelection(["a", "b", "c"], "c", terminal)).toEqual(["a", "b", "c"])
	})

	it("uses a box selection when no block is shown as selected", () => {
		expect(effectiveSelection(["a", "b"], null, terminal)).toEqual(["a", "b"])
	})

	it("ignores a stale Vue Flow selection: after a paste or an add, only the shown block", () => {
		// Ctrl-click a, b, c; paste: the pasted p is shown selected, a/b/c are still Vue Flow-selected
		expect(effectiveSelection(["a", "b", "c"], "p", terminal)).toEqual(["p"])
	})

	it("never includes Start or End", () => {
		expect(effectiveSelection(["__start__", "a"], "a", terminal)).toEqual(["a"])
		expect(effectiveSelection([], "__end__", terminal)).toEqual([])
		expect(effectiveSelection([], null, terminal)).toEqual([])
	})
})

describe("cF-8: a pasted optional binding keeps optional and default", () => {
	it("for an internal (re-pointed) reference and an existing uncopied one; a dangling one is still cleared", () => {
		const clip: Clipboard = {
			nodes: [
				cnode("a", "virustotal_ioc"),
				cnode("b", "format", {
					bindings: {
						value1: { node: "a", path: "text", optional: true, default: "n/a" },
						value2: { node: "k", path: "", optional: true, default: 7 },
						value3: { node: "k", optional: "yes", default: { x: 1 } },
						value4: { node: "gone", path: "", optional: true, default: "x" }
					}
				})
			],
			edges: [],
			anchor: { x: 0, y: 0 },
			canvas: "canvas-1"
		}
		let n = 0
		const result = remapClipboard(clip, { existingIds: new Set(["k"]), newId: () => `n${++n}`, taken: new Set(), at: { x: 0, y: 0 }, canvas: "canvas-1" })
		const b = result.nodes.find(x => x.type === "format")
		expect(b?.bindings.value1).toEqual({ node: "n1", path: "text", optional: true, default: "n/a" })
		expect(b?.bindings.value2).toEqual({ node: "k", path: "", optional: true, default: 7 })
		expect(b?.bindings.value3).toEqual({ node: "k", path: "", optional: "yes", default: { x: 1 } })
		expect(b?.bindings.value4).toBe("")
		expect(result.cleared).toBe(1)
		// an ordinary reference gains no key
		const plain = remapClipboard({ ...clip, nodes: [cnode("a", "x"), cnode("c", "format", { bindings: { v: { node: "a", path: "p" } } })] }, { existingIds: new Set(), newId: () => `m${++n}`, taken: new Set(), at: { x: 0, y: 0 } })
		expect(Object.keys(plain.nodes[1].bindings.v as object)).toEqual(["node", "path"])
	})
})
