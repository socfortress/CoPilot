/**
 * RB-32 (a): the block menu stays inside the window whatever its height. placeBlockMenu opens it below the anchor,
 * flips it above when it doesn't fit, else pins it inside the viewport (where `.rb-bm` scrolls); placeFlyout opens
 * the Utility flyout beside its parent (right, else left), below or above it in a narrow window, never on top of it.
 */
import { describe, expect, it } from "vitest"
import { BLOCK_MENU_MARGIN, BLOCK_MENU_WIDTH, placeBlockMenu, placeFlyout } from "../blockMenu"

const VW = 1024
const VH = 768
const W = BLOCK_MENU_WIDTH

function menu(x: number, y: number, height: number, vw = VW, vh = VH) {
	return placeBlockMenu({ x, y, width: W, height, vw, vh })
}

function inside(top: number, height: number, limit: number, vh = VH) {
	expect(top).toBeGreaterThanOrEqual(BLOCK_MENU_MARGIN)
	expect(top + Math.min(height, limit)).toBeLessThanOrEqual(vh - BLOCK_MENU_MARGIN)
}

describe("placeBlockMenu (RB-32)", () => {
	it("opens below the anchor when it fits", () => {
		const p = menu(100, 100, 300)
		expect(p.top).toBe(100)
		inside(p.top, 300, p.heightLimit)
	})

	it("flips above the anchor near the bottom of the window", () => {
		const p = menu(100, 700, 300)
		expect(p.top).toBe(400)
		inside(p.top, 300, p.heightLimit)
	})

	it("pins inside the viewport when neither side fits", () => {
		const p = menu(100, 500, 600)
		expect(p.top).toBe(160)
		expect(p.top + 600).toBe(VH - BLOCK_MENU_MARGIN)
	})

	it("a menu taller than the window is capped at the window and scrolls (heightLimit = vh - 16)", () => {
		const p = menu(100, 300, 2000)
		expect(p.top).toBe(BLOCK_MENU_MARGIN)
		expect(p.heightLimit).toBe(VH - 16)
		inside(p.top, 2000, p.heightLimit)
	})

	it("clamps left at both edges", () => {
		expect(menu(1000, 100, 300).left).toBe(VW - W - BLOCK_MENU_MARGIN)
		expect(menu(-50, 100, 300).left).toBe(BLOCK_MENU_MARGIN)
	})

	it("is inside the viewport for every anchor and height", () => {
		for (const y of [-40, 0, 8, 120, 380, 600, 760, 900]) {
			for (const h of [120, 320, 600, 760, 1500]) {
				const p = menu(200, y, h)
				inside(p.top, h, p.heightLimit)
				expect(p.left + W).toBeLessThanOrEqual(VW - BLOCK_MENU_MARGIN)
			}
		}
	})
})

describe("placeFlyout (RB-32)", () => {
	const base = { parentWidth: W, parentHeight: 400, width: W, height: 200, vw: VW, vh: VH }

	it("opens on the right when there is room", () => {
		const p = placeFlyout({ ...base, parentLeft: 100, parentTop: 100, rowTop: 180 })
		expect(p.side).toBe("right")
		expect(p.left).toBe(406)
		expect(p.top).toBe(180)
	})

	it("opens on the left near the right edge, never on top of the parent", () => {
		const p = placeFlyout({ ...base, parentLeft: 600, parentTop: 100, rowTop: 180 })
		expect(p.side).toBe("left")
		expect(p.left).toBe(294)
		// [294, 594] and [600, 900] are disjoint
		expect(p.left + W).toBeLessThan(600)
	})

	it("in a narrow window it goes below the parent, else above, without overlapping it", () => {
		const narrow = { ...base, vw: 500 }
		const below = placeFlyout({ ...narrow, parentLeft: 100, parentTop: 20, parentHeight: 300, rowTop: 100 })
		expect(below.side).toBe("below")
		expect(below.top).toBeGreaterThanOrEqual(20 + 300)
		expect(below.top + 200).toBeLessThanOrEqual(VH - BLOCK_MENU_MARGIN)
		const above = placeFlyout({ ...narrow, parentLeft: 100, parentTop: 450, parentHeight: 300, rowTop: 500 })
		expect(above.side).toBe("above")
		expect(above.top + 200).toBeLessThanOrEqual(450)
		expect(above.top).toBeGreaterThanOrEqual(BLOCK_MENU_MARGIN)
	})

	it("clamps its top so a flyout opened from a row near the bottom still fits", () => {
		const p = placeFlyout({ ...base, parentLeft: 100, parentTop: 300, rowTop: 740 })
		expect(p.side).toBe("right")
		expect(p.top + 200).toBeLessThanOrEqual(VH - BLOCK_MENU_MARGIN)
	})
})
