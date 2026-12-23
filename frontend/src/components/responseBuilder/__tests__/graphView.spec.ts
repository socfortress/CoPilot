/**
 * graphView (D10): the canvas's Start / End anchors and the dashed data-dependency edges, as pure functions.
 * The automated half of acceptance 3 lives here — stripVirtual removes every `__start__`/`__end__` node and
 * every derived or terminal-touching edge, and the real refs that build the launch/save payload never hold
 * one, so the backend sees no virtual node or edge.
 */
import { describe, expect, it } from "vitest"
import {
	deletableSelection,
	DERIVED_PREFIX,
	derivedEdges,
	emptyFlowEdge,
	END_ID,
	flowEdgesFor,
	isTerminalId,
	isVirtualEdge,
	leftViewFor,
	placeTerminals,
	portOffset,
	runOutcomeText,
	START_ID,
	startInputRows,
	stripVirtual,
	TERMINAL_GAP
} from "../graphView"

interface N {
	id: string
	data?: { bindings?: Record<string, unknown> | null; foreach?: { node?: string | null } | null }
}
function node(id: string, bindings: Record<string, unknown> = {}, foreach: { node?: string | null } | null = null): N {
	return { id, data: { bindings, foreach } }
}
const nodeRef = (id: string) => ({ node: id, path: "" })

describe("terminal ids", () => {
	it("names the anchors and recognises them", () => {
		expect(START_ID).toBe("__start__")
		expect(END_ID).toBe("__end__")
		expect(isTerminalId(START_ID)).toBe(true)
		expect(isTerminalId(END_ID)).toBe(true)
		expect(isTerminalId("a")).toBe(false)
		expect(isTerminalId(undefined)).toBe(false)
	})
})

describe("isVirtualEdge", () => {
	it("flags a derived edge by its id prefix", () => {
		expect(isVirtualEdge({ id: `${DERIVED_PREFIX}a->b`, source: "a", target: "b" })).toBe(true)
	})
	it("flags any edge that touches a terminal", () => {
		expect(isVirtualEdge({ id: "e1", source: START_ID, target: "a" })).toBe(true)
		expect(isVirtualEdge({ id: "e2", source: "a", target: END_ID })).toBe(true)
	})
	it("leaves a plain real edge alone, with or without an id", () => {
		expect(isVirtualEdge({ id: "e3", source: "a", target: "b" })).toBe(false)
		expect(isVirtualEdge({ source: "a", target: "b" })).toBe(false)
	})
})

describe("derivedEdges", () => {
	it("is empty for an empty graph", () => {
		expect(derivedEdges([], [])).toEqual([])
	})
	it("emits one dashed, non-selectable edge for a NodeRef binding", () => {
		const out = derivedEdges([node("a"), node("b", { ioc: nodeRef("a") })], [])
		expect(out).toHaveLength(1)
		expect(out[0].source).toBe("a")
		expect(out[0].target).toBe("b")
		expect(out[0].id.startsWith(DERIVED_PREFIX)).toBe(true)
		expect(out[0].selectable).toBe(false)
		expect(out[0].deletable).toBe(false)
	})
	it("drops a pair already joined by a solid user edge", () => {
		const out = derivedEdges([node("a"), node("b", { ioc: nodeRef("a") })], [{ source: "a", target: "b" }])
		expect(out).toEqual([])
	})
	it("emits an edge for a for-each source", () => {
		const out = derivedEdges([node("a"), node("b", {}, { node: "a" })], [])
		expect(out.map(e => `${e.source}->${e.target}`)).toEqual(["a->b"])
	})
	it("skips a self-reference", () => {
		expect(derivedEdges([node("a", { x: nodeRef("a") })], [])).toEqual([])
	})
	it("dedupes two bindings that read the same upstream node", () => {
		const out = derivedEdges([node("a"), node("b", { x: nodeRef("a"), y: nodeRef("a") })], [])
		expect(out).toHaveLength(1)
	})
	it("never references a terminal id", () => {
		const out = derivedEdges([node("a", { x: nodeRef(START_ID) }), node("b", { y: nodeRef("a") })], [])
		for (const e of out) {
			expect(isTerminalId(e.source)).toBe(false)
			expect(isTerminalId(e.target)).toBe(false)
		}
	})
	it("drops a binding whose source node was deleted (no edge to a missing node, as the executor requires)", () => {
		// "b" still reads from "a", but "a" is no longer in the graph — Vue Flow would log "node not found".
		const out = derivedEdges([node("b", { ioc: nodeRef("a") })], [])
		expect(out).toEqual([])
	})
})

describe("leftViewFor", () => {
	it("shows the Start pane for the Start anchor and the End pane for the End anchor", () => {
		expect(leftViewFor(START_ID, false)).toBe("start")
		expect(leftViewFor(END_ID, false)).toBe("end")
		// a terminal always wins, even if a block happened to be reported selected
		expect(leftViewFor(START_ID, true)).toBe("start")
	})
	it("shows Configure for a selected block and Add when nothing is selected", () => {
		// In the builder selectedId and selectedNode move together: a selected block id yields Configure,
		// no selection (null id, no node) yields Add.
		expect(leftViewFor("a", true)).toBe("configure")
		expect(leftViewFor(null, false)).toBe("add")
	})
})

describe("deletableSelection", () => {
	it("is false for the Start and End anchors and for no selection", () => {
		expect(deletableSelection(START_ID)).toBe(false)
		expect(deletableSelection(END_ID)).toBe(false)
		expect(deletableSelection(null)).toBe(false)
	})
	it("is true for a real block", () => {
		expect(deletableSelection("a")).toBe(true)
	})
})

describe("the canvas overlay is stripped before any payload (acceptance 3, composed)", () => {
	// Mirror flowNodes/flowEdges: the real blocks plus the Start/End anchors and the derived edges.
	it("a graph built with terminals and a derived edge has none after stripVirtual", () => {
		const blocks = [node("a"), node("b", { ioc: nodeRef("a") })]
		const realEdges = [{ id: "e", source: "a", target: "b" }]
		const flowNodes = [{ id: START_ID }, ...blocks, { id: END_ID }]
		// derivedEdges here is empty (a->b already has a solid edge), so add one by removing the solid edge
		const derived = derivedEdges([node("a"), node("c", { ioc: nodeRef("a") })], [])
		const flowEdges = [...realEdges, ...derived, { id: "e2", source: START_ID, target: "a" }, emptyFlowEdge()]
		const out = stripVirtual({ nodes: flowNodes, edges: flowEdges })
		expect(out.nodes.some(n => isTerminalId(n.id))).toBe(false)
		expect(out.edges.some(e => isVirtualEdge(e))).toBe(false)
		expect(out.edges).toEqual([{ id: "e", source: "a", target: "b" }])
	})
})

describe("stripVirtual", () => {
	it("removes terminal nodes and every derived or terminal-touching edge", () => {
		const graph = {
			nodes: [{ id: START_ID }, { id: "a" }, { id: "b" }, { id: END_ID }],
			edges: [
				{ source: START_ID, target: "a" },
				{ source: "a", target: END_ID },
				{ id: `${DERIVED_PREFIX}a->b`, source: "a", target: "b" },
				{ id: "e", source: "a", target: "b" }
			]
		}
		const out = stripVirtual(graph)
		expect(out.nodes.map(n => n.id)).toEqual(["a", "b"])
		expect(out.edges).toEqual([{ id: "e", source: "a", target: "b" }])
	})
	it("returns a clean graph unchanged", () => {
		const graph = { nodes: [{ id: "a" }], edges: [{ source: "a", target: "b" }] }
		const out = stripVirtual(graph)
		expect(out.nodes).toEqual([{ id: "a" }])
		expect(out.edges).toEqual([{ source: "a", target: "b" }])
	})
})

describe("placeTerminals", () => {
	it("puts Start above the top-most block and End below the bottom-most, over the blocks' centre", () => {
		const nodes = [{ position: { x: 100, y: 200 } }, { position: { x: 500, y: 700 } }]
		const { start, end } = placeTerminals(nodes)
		expect(start.y).toBeLessThan(200)
		expect(end.y).toBeGreaterThan(700)
		// Start/End sit over the blocks' horizontal centre (minX+maxX)/2, not pinned to the left-most card.
		expect(start.x).toBe(300)
		expect(end.x).toBe(300)
	})
	it("left-to-right: Start left of the left-most block, End right of the right-most, over their centre", () => {
		const nodes = [{ position: { x: 100, y: 200 } }, { position: { x: 500, y: 700 } }]
		const { start, end } = placeTerminals(nodes, { w: 400, h: 260 }, "LR")
		expect(start.x).toBeLessThan(100)
		expect(end.x).toBeGreaterThan(500)
		// both sit over the blocks' vertical centre (minY+maxY)/2
		expect(start.y).toBe(450)
		expect(end.y).toBe(450)
	})
	it("uses fixed defaults for an empty graph", () => {
		const { start, end } = placeTerminals([])
		expect(end.y).toBeGreaterThan(start.y)
	})
})

describe("flowEdgesFor (D12: the data-links gate)", () => {
	const blocks = [node("a"), node("b", { ioc: nodeRef("a") })]
	const solid = [{ id: "e", source: "a", target: "b" }]
	// a->b already has a solid edge, so give "b" a second upstream ("c") that has no solid edge to derive one
	const derivable = [node("a"), node("b", { ioc: nodeRef("a"), also: nodeRef("c") }), node("c")]

	it("includes the dashed derived edges while data links are visible", () => {
		const out = flowEdgesFor([{ id: "x", source: "b", target: "c" }], derivable, true)
		const derived = out.filter(e => e.id.startsWith(DERIVED_PREFIX))
		expect(derived.length).toBeGreaterThan(0)
		expect(out.some(e => e.id === "x")).toBe(true)
	})
	it("drops every derived edge when the toggle is off, keeping the solid ones", () => {
		const out = flowEdgesFor([{ id: "x", source: "b", target: "c" }], derivable, false)
		expect(out.some(e => e.id.startsWith(DERIVED_PREFIX))).toBe(false)
		expect(out.map(e => e.id)).toEqual(["x"])
	})
	it("shows only the Start -> End placeholder on an empty canvas, whatever the toggle", () => {
		expect(flowEdgesFor([], [], true)).toEqual([emptyFlowEdge()])
		expect(flowEdgesFor([], [], false)).toEqual([emptyFlowEdge()])
	})
	it("keeps the solid edges even when a pair has a derived counterpart suppressed", () => {
		// a->b is solid, so no derived a->b is added; the solid edge still shows with data links on
		const out = flowEdgesFor(solid, blocks, true)
		expect(out.some(e => e.id === "e")).toBe(true)
		expect(out.some(e => e.id.startsWith(DERIVED_PREFIX))).toBe(false)
	})
})

describe("emptyFlowEdge", () => {
	it("is a derived Start -> End placeholder", () => {
		const e = emptyFlowEdge()
		expect(e.source).toBe(START_ID)
		expect(e.target).toBe(END_ID)
		expect(isVirtualEdge(e)).toBe(true)
	})
})

describe("startInputRows", () => {
	const types = [
		{ key: "ip", label: "IP" },
		{ key: "host", label: "Host" },
		{ key: "user", label: "User" }
	]
	it("lists the set inputs and counts the unset", () => {
		const out = startInputRows({ ip: "1.2.3.4", host: "  ", user: "jdoe" }, types)
		expect(out.rows).toEqual([
			{ key: "ip", label: "IP", value: "1.2.3.4" },
			{ key: "user", label: "User", value: "jdoe" }
		])
		expect(out.unsetCount).toBe(1)
	})
	it("counts every input as unset when none are set", () => {
		expect(startInputRows({}, types).unsetCount).toBe(3)
	})
})

describe("runOutcomeText", () => {
	it("reads a completed dry run as what would run, never as a success (DE-3)", () => {
		// without the block rows, the server's ok_count is what would run
		const o = runOutcomeText("completed", true, 7, 9)
		expect(o.text).toBe("Dry run finished — 7 of 9 blocks would run")
		expect(o.tone).toBe("info")
		expect(o.icon).toBe("carbon:play-outline")
	})
	it("reads a completed run with its counts", () => {
		const o = runOutcomeText("completed", false, 9, 9)
		expect(o.text).toBe("Run completed — 9 of 9 succeeded")
		expect(o.tone).toBe("success")
	})
	it("reads a failed run and a pending approval", () => {
		expect(runOutcomeText("failed", false, 0, 3).text).toBe("Run failed. The run stopped: CoPilot hit an internal error")
		expect(runOutcomeText("awaiting_approval", false, 1, 3).text).toBe("Awaiting approval")
	})
})

// DE-2: the terminals placed by measured sizes never overlap a block (plus the 24px margin).
describe("placeTerminals with measured sizes", () => {
	interface Blk {
		id: string
		position: { x: number; y: number }
		w: number
		h: number
	}
	function hits(t: { x: number; y: number }, size: { w: number; h: number }, b: Blk): boolean {
		const m = 24
		return t.x < b.position.x + b.w + m && b.position.x < t.x + size.w + m && t.y < b.position.y + b.h + m && b.position.y < t.y + size.h + m
	}
	const blocks: Blk[] = [
		{ id: "a", position: { x: 0, y: 0 }, w: 300, h: 200 },
		{ id: "b", position: { x: 40, y: 260 }, w: 360, h: 900 }
	]
	const startSize = { w: 300, h: 220 }
	const endSize = { w: 280, h: 120 }
	const measured = (bs: Blk[]) => ({ sizeOf: (id: string) => bs.find(b => b.id === id), start: startSize, end: endSize })
	for (const dir of ["TB", "LR"] as const) {
		it(`${dir}: neither terminal touches a block, both centred on the measured extent`, () => {
			const { start, end } = placeTerminals(blocks, { w: 400, h: 260 }, dir, measured(blocks))
			for (const b of blocks) {
				expect(hits(start, startSize, b)).toBe(false)
				expect(hits(end, endSize, b)).toBe(false)
			}
			if (dir === "TB") {
				// extent x 0..400: centre 200
				expect(start.x + startSize.w / 2).toBe(200)
				expect(end.x + endSize.w / 2).toBe(200)
				expect(start.y + startSize.h).toBeLessThan(0)
				expect(end.y).toBeGreaterThan(1160)
			} else {
				// extent y 0..1160: centre 580
				expect(start.y + startSize.h / 2).toBe(580)
				expect(end.y + endSize.h / 2).toBe(580)
				expect(start.x + startSize.w).toBeLessThan(0)
				expect(end.x).toBeGreaterThan(400)
			}
		})
	}
	it("random block sets: the measured terminals never touch a block", () => {
		let seed = 7
		const rand = () => {
			seed = (seed * 1103515245 + 12345) % 2147483648
			return seed / 2147483648
		}
		for (let i = 0; i < 200; i++) {
			const bs: Blk[] = Array.from({ length: 1 + Math.floor(rand() * 12) }, (_, k) => ({
				id: `n${k}`,
				position: { x: rand() * 2000 - 500, y: rand() * 2000 - 500 },
				w: 264 + rand() * 96,
				h: 80 + rand() * 820
			}))
			for (const dir of ["TB", "LR"] as const) {
				const { start, end } = placeTerminals(bs, { w: 400, h: 260 }, dir, measured(bs))
				for (const b of bs) {
					expect(hits(start, startSize, b)).toBe(false)
					expect(hits(end, endSize, b)).toBe(false)
				}
			}
		}
	})
	it("an unknown size falls back to the box", () => {
		const { start } = placeTerminals([{ id: "x", position: { x: 0, y: 0 } }], { w: 400, h: 260 }, "TB", { sizeOf: () => undefined })
		expect(start).toEqual({ x: 0, y: -TERMINAL_GAP - 260 })
	})
})

describe("portOffset: how far a line runs straight out of a port", () => {
	const line = { sourceX: 0, sourceY: 0, targetX: 100, targetY: 200, sourcePosition: "bottom", targetPosition: "top" }

	it("is 20px, or half the gap between two cards closer than that, so its ends never cross", () => {
		expect(portOffset(line)).toBe(20)
		expect(portOffset({ ...line, targetY: 24 })).toBe(12)
		expect(portOffset({ ...line, targetX: 30, targetY: 500, sourcePosition: "right", targetPosition: "left" })).toBe(15)
	})

	it("stays 20px for a line back up the flow and for a failure path, which leaves from the side", () => {
		expect(portOffset({ ...line, targetY: -40 })).toBe(20)
		expect(portOffset({ ...line, targetY: 24, sourcePosition: "right" })).toBe(20)
	})
})
