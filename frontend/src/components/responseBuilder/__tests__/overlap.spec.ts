/**
 * DE-2, the pure overlap resolver: measured rectangles (plus a 24px margin) never overlap after spreadMeasured,
 * which is push-only (never left or up), keeps ranks aligned, leaves a set with no overlaps exactly as it was, is
 * idempotent and terminates. mergeBoxes keeps the largest size, resolveMode says when the builder may move cards,
 * and sameViewport tells an untouched view from one the analyst panned.
 */
import type { Rect } from "../overlap"
import { describe, expect, it } from "vitest"
import { clearGrown, mergeBoxes, OVERLAP_MARGIN, overlapDepths, overlappingPairs, rectsOverlap, resolveMode, sameViewport, spreadMeasured } from "../overlap"

function apply(rects: Rect[], positions: Map<string, { x: number; y: number }>): Rect[] {
	return rects.map(r => {
		const p = positions.get(r.id)
		return p ? { ...r, x: p.x, y: p.y } : r
	})
}

/** A seeded PRNG (mulberry32), so the fuzz is the same every run. */
function prng(seed: number): () => number {
	let a = seed >>> 0
	return () => {
		a = (a + 0x6D2B79F5) >>> 0
		let t = a
		t = Math.imul(t ^ (t >>> 15), t | 1)
		t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
		return ((t ^ (t >>> 14)) >>> 0) / 4294967296
	}
}

describe("rectsOverlap", () => {
	const a: Rect = { id: "a", x: 0, y: 0, w: 100, h: 100 }
	it("a gap of exactly the margin is no overlap; one pixel less is one", () => {
		expect(OVERLAP_MARGIN).toBe(24)
		expect(rectsOverlap(a, { id: "b", x: 124, y: 0, w: 100, h: 100 })).toBe(false)
		expect(rectsOverlap(a, { id: "b", x: 123, y: 0, w: 100, h: 100 })).toBe(true)
		expect(rectsOverlap(a, { id: "b", x: 0, y: 124, w: 100, h: 100 })).toBe(false)
		expect(rectsOverlap(a, { id: "b", x: 0, y: 123, w: 100, h: 100 })).toBe(true)
	})
	it("with margin 0 touching edges are no overlap", () => {
		expect(rectsOverlap(a, { id: "b", x: 100, y: 0, w: 100, h: 100 }, 0)).toBe(false)
		expect(rectsOverlap(a, { id: "b", x: 0, y: 100, w: 100, h: 100 }, 0)).toBe(false)
		expect(rectsOverlap(a, { id: "b", x: 99, y: 99, w: 100, h: 100 }, 0)).toBe(true)
	})
})

describe("spreadMeasured: a set with no overlaps", () => {
	const sets: Rect[][] = [
		[
			{ id: "a", x: 0, y: 0, w: 300, h: 200 },
			{ id: "b", x: 0, y: 260, w: 300, h: 200 }
		],
		// staggered, hand-laid side by side
		[
			{ id: "a", x: 0, y: 0, w: 300, h: 200 },
			{ id: "b", x: 330, y: 37, w: 280, h: 500 },
			{ id: "c", x: 640.5, y: 11.25, w: 264, h: 90 }
		]
	]
	for (const direction of ["TB", "LR"] as const) {
		it(`returns the exact input positions and moves nothing (${direction})`, () => {
			for (const rects of sets) {
				const out = spreadMeasured(rects, { direction })
				expect(out.moved).toEqual([])
				for (const r of rects) expect(out.positions.get(r.id)).toEqual({ x: r.x, y: r.y })
			}
		})
	}
})

/** The 4-block run of the design review, at its launch positions, measured with results. */
function fourBlockRun(direction: "TB" | "LR"): Rect[] {
	if (direction === "TB") {
		return [
			{ id: "decision_1", x: 0, y: 0, w: 300, h: 240 },
			{ id: "extract_indicator_1", x: 0, y: 200, w: 340, h: 420 }, // grown over decision_1's OK chip
			{ id: "format_1", x: 360, y: 200, w: 360, h: 480 }, // its own template runs under post_search
			{ id: "post_search_observations_1", x: 360, y: 600, w: 320, h: 300 }
		]
	}
	return [
		{ id: "decision_1", x: 0, y: 0, w: 300, h: 240 },
		{ id: "extract_indicator_1", x: 250, y: 0, w: 340, h: 420 },
		{ id: "format_1", x: 250, y: 400, w: 360, h: 480 },
		{ id: "post_search_observations_1", x: 600, y: 400, w: 320, h: 300 }
	]
}

describe("spreadMeasured: the 4-block run", () => {
	it("tB: no pair overlaps, the colliding rank moves down together, nothing moves left or up", () => {
		const rects = fourBlockRun("TB")
		const out = spreadMeasured(rects, { direction: "TB" })
		const after = apply(rects, out.positions)
		expect(overlappingPairs(after)).toEqual([])
		const p = (id: string) => out.positions.get(id) ?? { x: Number.NaN, y: Number.NaN }
		// extract_indicator_1 and format_1 started on one rank (y 200): they keep a shared y
		expect(p("extract_indicator_1").y).toBe(p("format_1").y)
		expect(p("extract_indicator_1").y).toBeGreaterThanOrEqual(240 + OVERLAP_MARGIN)
		for (const r of rects) {
			expect(p(r.id).x).toBeGreaterThanOrEqual(r.x)
			expect(p(r.id).y).toBeGreaterThanOrEqual(r.y)
		}
		expect(p("decision_1")).toEqual({ x: 0, y: 0 })
	})
	it("lR: the next column moves right, never down", () => {
		const rects = fourBlockRun("LR")
		const out = spreadMeasured(rects, { direction: "LR" })
		expect(overlappingPairs(apply(rects, out.positions))).toEqual([])
		const p = (id: string) => out.positions.get(id) ?? { x: Number.NaN, y: Number.NaN }
		expect(p("extract_indicator_1").x).toBe(300 + OVERLAP_MARGIN)
		expect(p("extract_indicator_1").y).toBe(0)
		expect(p("extract_indicator_1").x).toBe(p("format_1").x)
		for (const r of rects) {
			expect(p(r.id).x).toBeGreaterThanOrEqual(r.x)
			expect(p(r.id).y).toBeGreaterThanOrEqual(r.y)
		}
	})
})

describe("spreadMeasured: siblings in one rank", () => {
	it("tB siblings whose widths overlap push right; LR siblings push down", () => {
		const tb = spreadMeasured(
			[
				{ id: "a", x: 0, y: 0, w: 300, h: 200 },
				{ id: "b", x: 200, y: 10, w: 300, h: 200 }
			],
			{ direction: "TB" }
		)
		expect(tb.positions.get("b")).toEqual({ x: 324, y: 10 })
		expect(tb.moved).toEqual(["b"])
		const lr = spreadMeasured(
			[
				{ id: "a", x: 0, y: 0, w: 300, h: 200 },
				{ id: "b", x: 10, y: 150, w: 300, h: 200 }
			],
			{ direction: "LR" }
		)
		expect(lr.positions.get("b")).toEqual({ x: 10, y: 224 })
	})
	it("a collision on one side never shifts an unrelated band", () => {
		const rects: Rect[] = [
			{ id: "a", x: 0, y: 0, w: 300, h: 500 },
			{ id: "b", x: 0, y: 300, w: 300, h: 200 }, // under a, overlapping
			{ id: "far", x: 2000, y: 300, w: 300, h: 200 } // same rank as b, nowhere near a
		]
		const out = spreadMeasured(rects, { direction: "TB" })
		expect(overlappingPairs(apply(rects, out.positions))).toEqual([])
		// b's rank moves as a band (aligned), but an unrelated band further down is untouched
		const more: Rect[] = [...rects, { id: "late", x: 5000, y: 3000, w: 300, h: 200 }]
		const out2 = spreadMeasured(more, { direction: "TB" })
		expect(out2.positions.get("late")).toEqual({ x: 5000, y: 3000 })
		expect(out2.moved).not.toContain("late")
	})
})

describe("spreadMeasured: fuzz", () => {
	it("300 random sets in both directions: no overlap left, push-only, integer pushes, idempotent", () => {
		const rand = prng(1316)
		for (let i = 0; i < 300; i++) {
			const direction = i % 2 ? "LR" : "TB"
			const n = 2 + Math.floor(rand() * 39)
			const rects: Rect[] = []
			for (let k = 0; k < n; k++) {
				rects.push({
					id: k === 0 ? "__proto__" : `n${k}`,
					x: Math.round(rand() * 3000 * 4) / 4,
					y: Math.round(rand() * 3000 * 4) / 4,
					w: 264 + rand() * 96,
					h: 80 + rand() * 820
				})
			}
			const out = spreadMeasured(rects, { direction })
			const after = apply(rects, out.positions)
			expect(overlappingPairs(after)).toEqual([])
			for (const r of rects) {
				const p = out.positions.get(r.id)
				expect(p).toBeDefined()
				if (!p) continue
				expect(p.x).toBeGreaterThanOrEqual(r.x)
				expect(p.y).toBeGreaterThanOrEqual(r.y)
				if (out.moved.includes(r.id)) {
					expect(Number.isInteger(p.x) || p.x === r.x).toBe(true)
					expect(Number.isInteger(p.y) || p.y === r.y).toBe(true)
				}
			}
			const again = spreadMeasured(after, { direction })
			expect(again.moved).toEqual([])
		}
	})
	it("200 cards piled on one spot finish quickly", () => {
		const rects: Rect[] = Array.from({ length: 200 }, (_, k) => ({ id: `n${k}`, x: (k % 7) * 3, y: (k % 5) * 3, w: 360, h: 900 }))
		const t0 = performance.now()
		const out = spreadMeasured(rects, { direction: "TB" })
		expect(performance.now() - t0).toBeLessThan(2000)
		expect(overlappingPairs(apply(rects, out.positions))).toEqual([])
	})
})

describe("clearGrown: the cards a zoom laid one over the other", () => {
	const at = (id: string, x: number, y: number, h: number): Rect => ({ id, x, y, w: 304, h })
	const none = new Map<string, number>()

	it("moves the lower card down, clear of the one that grew over it, and what is under it in turn", () => {
		const out = clearGrown([at("a", 0, 0, 275), at("b", 200, 100, 160), at("c", 200, 300, 100), at("far", 900, 100, 160)], none)
		expect(out.moved).toEqual(["b", "c"])
		expect(out.positions.get("a")).toEqual({ x: 0, y: 0 })
		expect(out.positions.get("b")).toEqual({ x: 200, y: 275 + OVERLAP_MARGIN })
		expect(out.positions.get("c")).toEqual({ x: 200, y: 275 + OVERLAP_MARGIN + 160 + OVERLAP_MARGIN })
		expect(out.positions.get("far")).toEqual({ x: 900, y: 100 })
	})

	it("leaves cards that only come close, and never deepens an overlap the analyst made", () => {
		expect(clearGrown([at("a", 0, 0, 100), at("b", 0, 101, 100)], none).moved).toEqual([])
		const small = [at("a", 0, 0, 80), at("b", 100, 40, 80), at("c", 100, 130, 80)]
		const kept = overlapDepths(small)
		expect([...kept.values()]).toEqual([40])
		const grown = small.map(r => ({ ...r, h: 200 }))
		const out = clearGrown(grown, kept)
		expect(out.positions.get("b")).toEqual({ x: 100, y: 200 - 40 })
		expect(out.positions.get("c")).toEqual({ x: 100, y: 160 + 200 + OVERLAP_MARGIN })
		const after = grown.map(r => ({ ...r, ...out.positions.get(r.id) }))
		expect(clearGrown(after, kept).moved).toEqual([])
	})

	it("any layout: nothing overlaps after it, no card goes up or sideways, and a second pass moves nothing", () => {
		let seed = 7
		const rnd = (n: number) => (seed = (seed * 48271) % 2147483647) % n
		for (let round = 0; round < 200; round++) {
			const rects = Array.from({ length: 12 }, (_, i) => at(`n${i}`, rnd(1200), rnd(900), 80 + rnd(300)))
			const out = clearGrown(rects, none)
			const after = rects.map(r => ({ ...r, ...out.positions.get(r.id) }))
			expect(overlappingPairs(after, 0)).toEqual([])
			for (const [i, r] of after.entries()) {
				expect(r.x).toBe(rects[i].x)
				expect(r.y).toBeGreaterThanOrEqual(rects[i].y)
			}
			expect(clearGrown(after, none).moved).toEqual([])
		}
	})
})

describe("mergeBoxes", () => {
	it("keeps the largest size, ignores 0, NaN and Infinity, and says when an entry grew", () => {
		const memo = new Map<string, { w: number; h: number }>()
		expect(mergeBoxes(memo, [["a", { w: 300, h: 200 }]])).toBe(true)
		expect(mergeBoxes(memo, [["a", { w: 200, h: 100 }]])).toBe(false)
		expect(memo.get("a")).toEqual({ w: 300, h: 200 })
		expect(mergeBoxes(memo, [["a", { w: 250, h: 400 }]])).toBe(true)
		expect(memo.get("a")).toEqual({ w: 300, h: 400 })
		expect(mergeBoxes(memo, [["b", { w: 0, h: 100 }], ["c", { w: Number.NaN, h: 1 }], ["d", { w: Number.POSITIVE_INFINITY, h: 1 }]])).toBe(false)
		expect([...memo.keys()]).toEqual(["a"])
	})
})

describe("resolveMode", () => {
	const base = { loadPass: null, runOnCanvas: false, kind: "saved", dirty: false } as const
	it("is the documented truth table", () => {
		expect(resolveMode({ ...base, loadPass: "saved" })).toBe("saved")
		expect(resolveMode({ ...base, runOnCanvas: true })).toBe("view")
		expect(resolveMode({ ...base, loadPass: "view", kind: "template" })).toBe("view")
		expect(resolveMode({ ...base, kind: "template" })).toBe("view")
		expect(resolveMode({ ...base, kind: "template", dirty: true })).toBe("none")
		expect(resolveMode({ ...base })).toBe("none")
		expect(resolveMode({ ...base, kind: "new", dirty: true })).toBe("none")
	})
	it("a run on the canvas outranks an armed saved check: result growth is a view correction", () => {
		expect(resolveMode({ ...base, loadPass: "saved", runOnCanvas: true })).toBe("view")
		expect(resolveMode({ ...base, loadPass: "saved", runOnCanvas: true, dirty: true })).toBe("view")
	})
})

describe("sameViewport", () => {
	it("is true for an untouched viewport and false for a panned, zoomed or unknown one", () => {
		const fit = { x: 10, y: 20, zoom: 0.9 }
		expect(sameViewport({ x: 10.2, y: 19.8, zoom: 0.9 }, fit)).toBe(true)
		expect(sameViewport({ x: 60, y: 20, zoom: 0.9 }, fit)).toBe(false)
		expect(sameViewport({ x: 10, y: 20, zoom: 1.1 }, fit)).toBe(false)
		expect(sameViewport({ x: 10, y: 20, zoom: 0.9 }, null)).toBe(false)
	})
})
