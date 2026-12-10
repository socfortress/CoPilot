/**
 * DE-5c (pure): the smallest pan, at the same zoom, that brings a card's whole box into the visible canvas, REVEAL_MARGIN
 * inside the edge it was past (less when only a smaller margin lets it fit). Null when it is already fully visible or the
 * pane has no size. A card bigger than the visible part stays put while one of its ends shows, else its top (or left)
 * edge comes to the visible part's start. `inset` takes what covers each edge (a pane, the toolbar); paneCover says what
 * the opening pane will cover.
 */
import { describe, expect, it } from "vitest"
import { CANVAS_TOOLBAR_SAFE, paneCover, panToReveal, REVEAL_MARGIN } from "../useBlockPlacement"
import { RAIL_WIDTH } from "../workspace"

const BOX = { w: 280, h: 220 }
const DIMS = { width: 800, height: 600 }
const AT = (x: number, y: number, zoom = 1) => ({ x, y, zoom })

describe("panToReveal (DE-5c)", () => {
	it("a fully visible card needs no pan", () => {
		expect(panToReveal({ x: 100, y: 100 }, BOX, AT(0, 0), DIMS)).toBeNull()
		// touching the edges exactly is still fully visible
		expect(panToReveal({ x: 0, y: 0 }, BOX, AT(0, 0), DIMS)).toBeNull()
		expect(panToReveal({ x: 520, y: 380 }, BOX, AT(0, 0), DIMS)).toBeNull()
	})

	it("a card past the bottom edge moves up until its foot is the margin above it", () => {
		const next = panToReveal({ x: 100, y: 500 }, BOX, AT(0, 0), DIMS)
		expect(next).toEqual({ x: 0, y: 600 - REVEAL_MARGIN - (500 + 220) })
		expect(REVEAL_MARGIN).toBe(16)
	})

	it("a card past the top edge moves down to the margin", () => {
		expect(panToReveal({ x: 100, y: -50 }, BOX, AT(0, 0), DIMS)).toEqual({ x: 0, y: 16 + 50 })
	})

	it("past the left edge moves right; past the right edge moves left", () => {
		expect(panToReveal({ x: -30, y: 100 }, BOX, AT(0, 0), DIMS)).toEqual({ x: 46, y: 0 })
		expect(panToReveal({ x: 600, y: 100 }, BOX, AT(0, 0), DIMS)).toEqual({ x: 800 - 16 - 880, y: 0 })
	})

	it("both axes at once, keeping the existing pan", () => {
		expect(panToReveal({ x: 600, y: 500 }, BOX, AT(10, 20), DIMS)).toEqual({ x: 10 + (800 - 16 - 890), y: 20 + (600 - 16 - 740) })
	})

	it("scales with the zoom", () => {
		// zoom 0.5: the card is 140×110 on screen, starting at (250, 300) with this pan, so its foot is at 410 of 400
		expect(panToReveal({ x: 500, y: 600 }, BOX, AT(0, 0, 0.5), { width: 800, height: 400 })).toEqual({ x: 0, y: 400 - 16 - (300 + 110) })
		// zoom 1.5: 420×330 on screen, starting at y=450
		expect(panToReveal({ x: 0, y: 300 }, BOX, AT(0, 0, 1.5), DIMS)).toEqual({ x: 0, y: 600 - 16 - (450 + 330) })
	})

	it("an axis where the card is larger than the canvas stays put while one of its ends shows; the other still moves", () => {
		const tall = { w: 280, h: 900 }
		// its top shows (500 of 600)
		expect(panToReveal({ x: 600, y: 500 }, tall, AT(0, 0), DIMS)).toEqual({ x: 800 - 16 - 880, y: 0 })
		// its foot shows (top at -400, foot at 500)
		expect(panToReveal({ x: 100, y: -400 }, tall, AT(0, 0), DIMS)).toBeNull()
		// exactly filling the canvas is fully visible
		expect(panToReveal({ x: 100, y: 10 }, { w: 280, h: 590 }, AT(0, 0), DIMS)).toBeNull()
	})

	it("a card bigger than the canvas with both ends out of view brings its top to the canvas's top", () => {
		// top at -100, foot at 800 of 600: neither end shows, so the header comes into view
		expect(panToReveal({ x: 100, y: -100 }, { w: 280, h: 900 }, AT(0, 0), DIMS)).toEqual({ x: 0, y: 100 })
		// wholly below the canvas and too big: its top to the canvas's top
		expect(panToReveal({ x: 100, y: 700 }, { w: 280, h: 900 }, AT(0, 0), DIMS)).toEqual({ x: 0, y: -700 })
	})

	it("a card that fits the canvas but not with both margins is still brought fully into view, with a smaller margin", () => {
		// 380 of 400: 10px of room on each side
		const next = panToReveal({ x: 100, y: -50 }, { w: 280, h: 380 }, AT(0, 0), { width: 800, height: 400 })
		expect(next).toEqual({ x: 0, y: 60 })
		const top = -50 + (next?.y ?? 0)
		expect(top).toBeGreaterThanOrEqual(0)
		expect(top + 380).toBeLessThanOrEqual(400)
	})

	it("insets shrink the visible part: the card lands inside what a pane and the toolbar leave", () => {
		// the Data pane covers the right 440px, the toolbar the bottom 56px
		const inset = { right: 440, bottom: CANVAS_TOOLBAR_SAFE }
		expect(panToReveal({ x: 300, y: 500 }, BOX, AT(0, 0), DIMS, REVEAL_MARGIN, inset)).toEqual({
			x: 360 - 16 - 580,
			y: 600 - CANVAS_TOOLBAR_SAFE - 16 - 720
		})
		// the Build pane covers the left 380px
		expect(panToReveal({ x: 40, y: 40 }, BOX, AT(0, 0), DIMS, REVEAL_MARGIN, { left: 380 })).toEqual({ x: 380 + 16 - 40, y: 0 })
		// a card already inside what is left: no pan
		expect(panToReveal({ x: 450, y: 40 }, BOX, AT(0, 0), DIMS, REVEAL_MARGIN, { left: 380 })).toBeNull()
		// nothing left visible on an axis: that axis stays put
		expect(panToReveal({ x: 40, y: 500 }, BOX, AT(0, 0), DIMS, REVEAL_MARGIN, { left: 800 })).toEqual({ x: 0, y: 600 - 16 - 720 })
		// negative or non-finite insets read as 0
		expect(panToReveal({ x: 100, y: 100 }, BOX, AT(0, 0), DIMS, REVEAL_MARGIN, { left: -50, bottom: Number.NaN })).toBeNull()
	})

	it("no pane size yet: no pan", () => {
		expect(panToReveal({ x: 100, y: 500 }, BOX, AT(0, 0), { width: 0, height: 0 })).toBeNull()
		expect(panToReveal({ x: 100, y: 500 }, BOX, AT(0, 0), { width: 800, height: Number.NaN })).toBeNull()
	})

	it("a zero zoom reads as 1 (as outsideView does)", () => {
		expect(panToReveal({ x: 100, y: 500 }, BOX, AT(0, 0, 0), DIMS)).toEqual({ x: 0, y: 600 - 16 - 720 })
	})
})

describe("paneCover (DE-5c)", () => {
	it("docked: a pane leaving its rail narrows the canvas from its right edge by its width less the rail", () => {
		expect(paneCover({ mode: "docked", side: "right", state: "rail", paneWidth: 440, canvasWidth: 800 })).toEqual({ right: 440 - RAIL_WIDTH })
		// the Build pane too: Vue Flow's origin moves with the canvas's left edge, so the cut is on the right
		expect(paneCover({ mode: "docked", side: "left", state: "rail", paneWidth: 380, canvasWidth: 800 })).toEqual({ right: 380 - RAIL_WIDTH })
	})

	it("docked and already open: nothing changes", () => {
		expect(paneCover({ mode: "docked", side: "right", state: "docked", paneWidth: 440, canvasWidth: 800 })).toEqual({})
	})

	it("overlay: the pane floats over its own side, at most the canvas's width", () => {
		expect(paneCover({ mode: "overlay", side: "right", state: "rail", paneWidth: 440, canvasWidth: 800 })).toEqual({ right: 440 })
		expect(paneCover({ mode: "overlay", side: "left", state: "overlay", paneWidth: 380, canvasWidth: 800 })).toEqual({ left: 380 })
		expect(paneCover({ mode: "overlay", side: "left", state: "rail", paneWidth: 380, canvasWidth: 300 })).toEqual({ left: 300 })
	})

	it("a sheet or the maximized Data pane covers the whole canvas: null", () => {
		expect(paneCover({ mode: "sheet", side: "right", state: "rail", paneWidth: 440, canvasWidth: 800 })).toBeNull()
		expect(paneCover({ mode: "docked", side: "right", state: "maximized", paneWidth: 440, canvasWidth: 800 })).toBeNull()
	})

	it("a width that isn't a number reads as 0", () => {
		expect(paneCover({ mode: "overlay", side: "right", state: "rail", paneWidth: Number.NaN, canvasWidth: 800 })).toEqual({ right: 0 })
	})
})
