/**
 * PB-4: the canvas fit's maths (canvasFit.ts). An open overlay pane covers RAIL_WIDTH plus its width of the canvas,
 * clamped to its own max-width; a docked pane, a rail, a sheet or the maximized pane covers nothing to fit around;
 * too little left visible uses the whole canvas. The fit centres a graph that fits in the visible area, keeps a
 * readable zoom when asked, and shows a graph too large from its start rather than centred off both edges.
 */
import { describe, expect, it } from "vitest"
import { boundsOf, FIT_EDGE, fitNodes, fitViewport, grownTerminal, visibleInsets } from "../canvasFit"
import { canvasScale } from "../overlap"
import { CANVAS_MIN, OVERLAY_GAP, RAIL_WIDTH } from "../workspace"

describe("visibleInsets", () => {
	it("covers nothing for a docked pane, a rail, a sheet or the maximized pane", () => {
		for (const state of ["docked", "rail", "sheet", "maximized"] as const) {
			expect(visibleInsets({ leftState: state, rightState: state, leftWidth: 380, rightWidth: 440, canvasWidth: 1000 })).toEqual({
				left: 0,
				right: 0
			})
		}
	})

	it("an overlay covers its rail's width plus its own, from its side", () => {
		expect(visibleInsets({ leftState: "overlay", rightState: "rail", leftWidth: 380, rightWidth: 440, canvasWidth: 1000 })).toEqual({
			left: RAIL_WIDTH + 380,
			right: 0
		})
		expect(visibleInsets({ leftState: "rail", rightState: "overlay", leftWidth: 380, rightWidth: 440, canvasWidth: 1000 })).toEqual({
			left: 0,
			right: RAIL_WIDTH + 440
		})
	})

	it("clamps an overlay to its max-width, and uses the whole canvas when too little is left", () => {
		// clamped to canvas - RAIL_WIDTH - OVERLAY_GAP, an overlay leaves only OVERLAY_GAP (< CANVAS_MIN): the whole canvas is used
		expect(RAIL_WIDTH + (1000 - RAIL_WIDTH - OVERLAY_GAP)).toBe(1000 - OVERLAY_GAP)
		expect(OVERLAY_GAP).toBeLessThan(CANVAS_MIN)
		expect(visibleInsets({ leftState: "overlay", rightState: "rail", leftWidth: 5000, rightWidth: 0, canvasWidth: 1000 })).toEqual({ left: 0, right: 0 })
		// just enough left visible: the overlay's inset stands
		const fits = 1000 - RAIL_WIDTH - CANVAS_MIN
		expect(visibleInsets({ leftState: "overlay", rightState: "rail", leftWidth: fits, rightWidth: 0, canvasWidth: 1000 })).toEqual({
			left: 1000 - CANVAS_MIN,
			right: 0
		})
		const tight = 1000 - RAIL_WIDTH - (CANVAS_MIN - 1)
		expect(visibleInsets({ leftState: "overlay", rightState: "rail", leftWidth: tight, rightWidth: 0, canvasWidth: 1000 })).toEqual({ left: 0, right: 0 })
	})
})

describe("boundsOf", () => {
	it("ignores blocks not painted yet, and is null without any", () => {
		expect(
			boundsOf([
				{ x: 10, y: 20, w: 100, h: 50 },
				{ x: 300, y: -40, w: 0, h: 0 },
				{ x: 200, y: 100, w: 50, h: 60 }
			])
		).toEqual({ x: 10, y: 20, w: 240, h: 140 })
		expect(boundsOf([{ x: 0, y: 0, w: 0, h: 10 }])).toBeNull()
		expect(boundsOf([])).toBeNull()
	})
})

describe("fitViewport", () => {
	const base = { width: 1000, height: 700, padding: 0.15, minZoom: 0.3, maxZoom: 1 }

	it("centres a small graph in the visible area, never past 100%", () => {
		const vp = fitViewport({ ...base, bounds: { x: 0, y: 0, w: 200, h: 100 }, insets: { left: 420, right: 0 } })
		expect(vp).not.toBeNull()
		if (!vp) return
		expect(vp.zoom).toBe(1)
		// the graph's middle is the visible area's middle: (420 + 1000) / 2
		expect(vp.x + 100 * vp.zoom).toBeCloseTo((420 + 1000) / 2)
		expect(vp.y + 50 * vp.zoom).toBeCloseTo(350)
		expect(vp.x).toBeGreaterThanOrEqual(420)
	})

	it("keeps a readable zoom for a wide graph and shows it from its start", () => {
		const vp = fitViewport({ ...base, bounds: { x: 100, y: 0, w: 4000, h: 300 }, insets: { left: 420, right: 0 }, readableZoom: 0.6 })
		expect(vp).not.toBeNull()
		if (!vp) return
		expect(vp.zoom).toBe(0.6)
		// the graph's left edge sits just inside the visible area
		expect(vp.x + 100 * vp.zoom).toBeCloseTo(420 + FIT_EDGE)
		// it fits vertically, so it is centred there
		expect(vp.y + 150 * vp.zoom).toBeCloseTo(350)
	})

	it("without a readable floor, a graph too wide even at the minimum zoom is start-anchored, not centred", () => {
		const vp = fitViewport({ ...base, bounds: { x: 0, y: 0, w: 6000, h: 200 }, insets: { left: 0, right: 0 } })
		expect(vp).not.toBeNull()
		if (!vp) return
		expect(vp.zoom).toBe(0.3)
		expect(vp.x).toBe(FIT_EDGE)
	})

	it("fits a graph that fits at a lower zoom whole (Fit shows every block)", () => {
		const vp = fitViewport({ ...base, bounds: { x: 0, y: 0, w: 2000, h: 300 }, insets: { left: 0, right: 0 } })
		expect(vp).not.toBeNull()
		if (!vp) return
		expect(vp.zoom).toBeCloseTo(1000 / (2000 * 1.15))
		expect(vp.x).toBeGreaterThanOrEqual(0)
		expect(vp.x + 2000 * vp.zoom).toBeLessThanOrEqual(1000)
	})

	it("is null without a canvas size or anything to fit", () => {
		expect(fitViewport({ ...base, width: 0, bounds: { x: 0, y: 0, w: 10, h: 10 }, insets: { left: 0, right: 0 } })).toBeNull()
		expect(fitViewport({ ...base, height: 0, bounds: { x: 0, y: 0, w: 10, h: 10 }, insets: { left: 0, right: 0 } })).toBeNull()
		expect(fitViewport({ ...base, bounds: null, insets: { left: 0, right: 0 } })).toBeNull()
	})
})

describe("the Start and End pills in a fit", () => {
	const pill = { x: 100, y: 50, w: 100, h: 30 }

	it("grow from the edge their port sits on, away from the blocks, centred across the flow", () => {
		expect(grownTerminal(pill, "start", "TB", 2)).toEqual({ x: 50, y: 20, w: 200, h: 60 })
		expect(grownTerminal(pill, "end", "TB", 2)).toEqual({ x: 50, y: 50, w: 200, h: 60 })
		expect(grownTerminal(pill, "start", "LR", 2)).toEqual({ x: 0, y: 35, w: 200, h: 60 })
		expect(grownTerminal(pill, "end", "LR", 2)).toEqual({ x: 100, y: 35, w: 200, h: 60 })
		expect(grownTerminal(pill, "start", "LR", 1)).toEqual(pill)
	})

	const base = { width: 1000, height: 700, insets: { left: 0, right: 0 }, padding: 0.15, minZoom: 0.3, maxZoom: 1, direction: "LR" as const }
	const wide = [
		{ x: 0, y: 0, w: 150, h: 30, terminal: "start" as const },
		{ x: 270, y: -50, w: 3000, h: 130 },
		{ x: 3390, y: 0, w: 70, h: 30, terminal: "end" as const }
	]

	it("a graph shown from its start keeps the whole grown Start pill FIT_EDGE inside the canvas", () => {
		const vp = fitNodes({ ...base, nodes: wide, readableZoom: 0.67 })
		expect(vp?.zoom).toBe(0.67)
		if (!vp) return
		const start = grownTerminal(wide[0], "start", "LR", canvasScale(vp.zoom))
		expect(start.x).toBeLessThan(0)
		expect(vp.x + start.x * vp.zoom).toBeCloseTo(FIT_EDGE)
	})

	it("a whole-graph fit holds both grown pills", () => {
		const nodes = wide.map((n, i) => (i === 1 ? { ...n, w: 1500 } : i === 2 ? { ...n, x: 1890 } : n))
		const vp = fitNodes({ ...base, nodes })
		expect(vp).not.toBeNull()
		if (!vp) return
		const k = canvasScale(vp.zoom)
		expect(k).toBeGreaterThan(1)
		const start = grownTerminal(nodes[0], "start", "LR", k)
		const end = grownTerminal(nodes[2], "end", "LR", k)
		expect(vp.x + start.x * vp.zoom).toBeGreaterThan(0)
		expect(vp.x + (end.x + end.w) * vp.zoom).toBeLessThan(1000)
	})

	it("at the Detail zoom is the plain fit, and null with nothing measured", () => {
		const small = [{ x: 0, y: 0, w: 100, h: 30, terminal: "start" as const }, { x: 200, y: 0, w: 248, h: 100 }]
		expect(fitNodes({ ...base, nodes: small })).toEqual(fitViewport({ ...base, bounds: boundsOf(small) }))
		expect(fitNodes({ ...base, nodes: [] })).toBeNull()
	})
})
