/**
 * PB-4: the canvas fit's maths (canvasFit.ts). An open overlay pane covers RAIL_WIDTH plus its width of the canvas,
 * clamped to its own max-width; a docked pane, a rail, a sheet or the maximized pane covers nothing to fit around;
 * too little left visible uses the whole canvas. The fit centres a graph that fits in the visible area, keeps a
 * readable zoom when asked, and shows a graph too large from its start rather than centred off both edges.
 */
import { describe, expect, it } from "vitest"
import { boundsOf, FIT_EDGE, fitViewport, LOAD_START_TOP, LOAD_START_ZOOM, visibleInsets } from "../canvasFit"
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

describe("fitViewport opening a large playbook on its Start block (#1473)", () => {
	const base = { width: 1000, height: 700, padding: 0.15, minZoom: 0.3, maxZoom: 1, insets: { left: 0, right: 0 } }
	const anchor = { x: 2000, y: 0, w: 260, h: 90 }

	it("opens a tree too wide and too tall at 70%, the Start block centred across and at the top", () => {
		const vp = fitViewport({ ...base, bounds: { x: 0, y: 0, w: 4500, h: 3000 }, readableZoom: LOAD_START_ZOOM, anchor })
		expect(vp?.zoom).toBe(0.7)
		if (!vp) return
		expect(vp.x + (anchor.x + anchor.w / 2) * vp.zoom).toBeCloseTo(500)
		expect(vp.y + anchor.y * vp.zoom).toBeCloseTo(LOAD_START_TOP)
	})

	it("keeps a playbook that fits readably fitted and centred, whatever its Start block", () => {
		const vp = fitViewport({ ...base, bounds: { x: 0, y: 0, w: 600, h: 400 }, readableZoom: LOAD_START_ZOOM, anchor: { x: 170, y: 0, w: 260, h: 90 } })
		expect(vp?.zoom).toBe(1)
		if (!vp) return
		expect(vp.x + 300 * vp.zoom).toBeCloseTo(500)
	})

	it("in a left-to-right layout puts the Start block at the left edge, centred vertically", () => {
		const vp = fitViewport({ ...base, bounds: { x: 0, y: 0, w: 5000, h: 3000 }, readableZoom: LOAD_START_ZOOM, anchor: { x: 0, y: 1400, w: 260, h: 90 }, direction: "LR" })
		if (!vp) throw new Error("no viewport")
		expect(vp.x).toBeCloseTo(LOAD_START_TOP)
		expect(vp.y + 1445 * vp.zoom).toBeCloseTo(350)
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
