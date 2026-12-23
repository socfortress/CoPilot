/**
 * The expanded run's flow map geometry (runFlowMap.ts): the graph scaled into the column from the canvas positions
 * (each axis by its own factor), never larger than half size, never so small that two boxes touch, centred when
 * narrower than the column, Start and End just outside the blocks, with an elbow per edge. It always flows down: a
 * left-to-right canvas is turned.
 */
import { describe, expect, it } from "vitest"
import { flowMapLayout, MAP_BOX, MAP_GAP, MAP_MAX_SCALE, MAP_PAD, MAP_TERMINAL } from "../runFlowMap"

const column = [
	{ id: "s", x: 80, y: -200, terminal: "start" as const },
	{ id: "a", x: 0, y: 0 },
	{ id: "b", x: 0, y: 340 },
	{ id: "c", x: -456, y: 680 },
	{ id: "d", x: 456, y: 680 },
	{ id: "e", x: 80, y: 1000, terminal: "end" as const }
]
const edges = [
	{ id: "sa", source: "s", target: "a" },
	{ id: "ab", source: "a", target: "b" },
	{ id: "bc", source: "b", target: "c" },
	{ id: "bd", source: "b", target: "d" }
]

function overlaps(a: { x: number; y: number; w: number; h: number }, b: { x: number; y: number; w: number; h: number }): boolean {
	return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
}

describe("flowMapLayout", () => {
	it("is empty for an empty canvas", () => {
		const m = flowMapLayout([], [], { availW: 300, maxH: 300 })
		expect(m.boxes).toEqual([])
		expect(m.paths).toEqual([])
		expect(m.height).toBe(0)
	})

	it("fits the graph into the column and its height, every box inside the map", () => {
		const m = flowMapLayout(column, edges, { availW: 300, maxH: 300 })
		expect(m.width).toBe(300)
		expect(m.height).toBeLessThanOrEqual(300)
		expect(m.scaleX).toBeLessThanOrEqual(MAP_MAX_SCALE)
		expect(m.scaleY).toBeLessThanOrEqual(MAP_MAX_SCALE)
		for (const b of m.boxes) {
			expect(b.x).toBeGreaterThanOrEqual(0)
			expect(b.y).toBeGreaterThanOrEqual(0)
			expect(b.x + b.w).toBeLessThanOrEqual(m.width)
			expect(b.y + b.h).toBeLessThanOrEqual(m.height)
		}
	})

	it("draws a block as a box and a terminal as a small pill", () => {
		const m = flowMapLayout(column, edges, { availW: 300, maxH: 300 })
		const byId = Object.fromEntries(m.boxes.map(b => [b.id, b]))
		const a = byId.a
		const s = byId.s
		expect(a.terminal).toBe(null)
		expect(a.h).toBe(MAP_BOX.h)
		expect(a.w).toBeGreaterThanOrEqual(MAP_BOX.minW)
		expect(a.w).toBeLessThanOrEqual(MAP_BOX.maxW)
		expect(s.terminal).toBe("start")
		expect([s.w, s.h]).toEqual([MAP_TERMINAL.w, MAP_TERMINAL.h])
	})

	it("never draws the graph larger than half its canvas size, and centres it in the column", () => {
		const two = [
			{ id: "a", x: 0, y: 0 },
			{ id: "b", x: 0, y: 200 }
		]
		const m = flowMapLayout(two, [], { availW: 300, maxH: 400 })
		expect(m.scaleY).toBe(MAP_MAX_SCALE)
		const [a, b] = m.boxes
		expect(b.y - a.y).toBe(100)
		// one column of boxes sits in the middle of the map
		expect(a.x + a.w / 2).toBeCloseTo(150, 0)
		expect(a.y).toBe(MAP_PAD)
	})

	it("never lets two boxes touch: a graph too large for the column keeps its boxes apart and grows past it", () => {
		const many = Array.from({ length: 40 }, (_, i) => ({ id: `n${i}`, x: (i % 8) * 356, y: Math.floor(i / 8) * 220 }))
		const m = flowMapLayout(many, [], { availW: 300, maxH: 300 })
		expect(m.width).toBeGreaterThan(300)
		for (let i = 0; i < m.boxes.length; i++) {
			for (let j = i + 1; j < m.boxes.length; j++) expect(overlaps(m.boxes[i], m.boxes[j]), `${i} and ${j}`).toBe(false)
		}
		// neighbours on a row keep the gap
		const row = m.boxes.filter(b => b.y === m.boxes[0].y).sort((x, y) => x.x - y.x)
		expect(row[1].x - (row[0].x + row[0].w)).toBeGreaterThanOrEqual(MAP_GAP - 1)
	})

	it("a tall graph fits the height without growing wider: each axis has its own factor", () => {
		// nine rows 340 apart, one of them four blocks wide (456 apart): the canvas of a real playbook
		const tall = [
			{ id: "s", x: -160, y: -150, terminal: "start" as const },
			{ id: "r0", x: -200, y: 0 },
			...[-884, -428, 28, 484].map((x, i) => ({ id: `w${i}`, x, y: 340 })),
			...Array.from({ length: 6 }, (_, i) => ({ id: `r${i + 2}`, x: -200, y: 340 * (i + 2) })),
			{ id: "e", x: -132, y: 2886, terminal: "end" as const }
		]
		const m = flowMapLayout(tall, [], { availW: 300, maxH: 356 })
		expect(m.width).toBe(300)
		expect(m.height).toBeLessThanOrEqual(356)
		expect(m.scaleX).toBeGreaterThan(m.scaleY)
		for (let i = 0; i < m.boxes.length; i++) {
			for (let j = i + 1; j < m.boxes.length; j++) expect(overlaps(m.boxes[i], m.boxes[j]), `${m.boxes[i].id} and ${m.boxes[j].id}`).toBe(false)
		}
	})

	it("a map too short for the graph grows taller (it scrolls), never wider than its column", () => {
		const tall = [
			{ id: "r0", x: -200, y: 0 },
			...[-884, -428, 28, 484].map((x, i) => ({ id: `w${i}`, x, y: 340 })),
			...Array.from({ length: 6 }, (_, i) => ({ id: `r${i + 2}`, x: -200, y: 340 * (i + 2) }))
		]
		const m = flowMapLayout(tall, [], { availW: 248, maxH: 160 })
		expect(m.width).toBe(248)
		expect(m.height).toBeGreaterThan(160)
		for (let i = 0; i < m.boxes.length; i++) {
			for (let j = i + 1; j < m.boxes.length; j++) expect(overlaps(m.boxes[i], m.boxes[j]), `${m.boxes[i].id} and ${m.boxes[j].id}`).toBe(false)
		}
	})

	it("start sits before the first block and End after the last, however close they are on the canvas", () => {
		const close = [
			{ id: "s", x: 80, y: -60, terminal: "start" as const },
			{ id: "a", x: 0, y: 0 },
			{ id: "b", x: 0, y: 2000 },
			{ id: "e", x: 80, y: 2060, terminal: "end" as const }
		]
		const m = flowMapLayout(close, [], { availW: 300, maxH: 200 })
		const byId = Object.fromEntries(m.boxes.map(b => [b.id, b]))
		expect(byId.s.y + byId.s.h).toBeLessThanOrEqual(byId.a.y - MAP_GAP)
		expect(byId.e.y).toBeGreaterThanOrEqual(byId.b.y + byId.b.h + MAP_GAP)
		expect(byId.s.y).toBe(MAP_PAD)
	})

	it("draws an edge from its source's foot to its target's head, an elbow when they are not in line", () => {
		const m = flowMapLayout(column, edges, { availW: 300, maxH: 300 })
		const byId = Object.fromEntries(m.boxes.map(b => [b.id, b]))
		const paths = Object.fromEntries(m.paths.map(p => [p.id, p.d]))
		const ab = paths.ab
		// straight down: same centre
		expect(ab).toBe(`M${byId.a.x + byId.a.w / 2} ${byId.a.y + byId.a.h}L${byId.b.x + byId.b.w / 2} ${byId.b.y}`)
		const bc = paths.bc
		expect(bc.startsWith(`M${byId.b.x + byId.b.w / 2} ${byId.b.y + byId.b.h}V`)).toBe(true)
		expect(bc.endsWith(`V${byId.c.y}`)).toBe(true)
		expect(bc).toContain("Q")
	})

	it("turns a left-to-right canvas so that it flows down the column, without scrolling sideways", () => {
		// a real template's canvas: nine blocks along the flow, a fork of four side by side
		const lr = [
			{ id: "s", x: -200, y: 390, terminal: "start" as const },
			{ id: "r0", x: 0, y: 300 },
			...[0, 200, 400, 600].map((y, i) => ({ id: `w${i}`, x: 380, y })),
			...Array.from({ length: 6 }, (_, i) => ({ id: `r${i + 2}`, x: 380 * (i + 2), y: 300 })),
			{ id: "e", x: 3040, y: 328, terminal: "end" as const }
		]
		const m = flowMapLayout(lr, [{ id: "e1", source: "r0", target: "w0" }, { id: "e0", source: "s", target: "r0" }], { availW: 300, maxH: 356, direction: "LR" })
		const byId = Object.fromEntries(m.boxes.map(b => [b.id, b]))
		expect(m.width).toBe(300)
		expect(m.height).toBeLessThanOrEqual(356)
		// along the flow is down; side by side stays side by side
		expect(byId.s.y + byId.s.h).toBeLessThanOrEqual(byId.r0.y - MAP_GAP)
		expect(byId.r0.y + byId.r0.h).toBeLessThanOrEqual(byId.w0.y - MAP_GAP + 1)
		expect(byId.w0.y).toBe(byId.w3.y)
		expect(byId.w0.x).toBeLessThan(byId.w3.x)
		expect(byId.e.y).toBeGreaterThanOrEqual(byId.r7.y + byId.r7.h + MAP_GAP)
		// Start is in line with the block it joins, wherever its card's size left it on the canvas
		expect(byId.s.x + byId.s.w / 2).toBeCloseTo(byId.r0.x + byId.r0.w / 2, 0)
		expect(m.paths[0].d.startsWith(`M${byId.r0.x + byId.r0.w / 2} ${byId.r0.y + byId.r0.h}V`)).toBe(true)
	})

	it("skips an edge whose block is not on the canvas, and a self-loop", () => {
		const m = flowMapLayout(column, [...edges, { id: "x", source: "a", target: "gone" }, { id: "loop", source: "a", target: "a" }], { availW: 300, maxH: 300 })
		expect(m.paths.map(p => p.id)).toEqual(["sa", "ab", "bc", "bd"])
	})
})
