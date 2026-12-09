/**
 * RB-32 (b): the top bar's priority overflow. planToolbarOverflow folds Settings, then Library, then Post summary, then
 * the Editor/Apps/Approvals segment into ⋯ until the actions fit the bar's own width; Dry run, Save, Launch, Cancel run
 * and ⋯ never fold. Nothing folds before the bar is measured, folded actions come back as it widens, and the row may wrap
 * only when the actions that never fold don't fit on their own.
 */
import type { ToolbarFoldId } from "../toolbarOverflow"
import { describe, expect, it } from "vitest"
import { isToolbarFoldId, planToolbarLayout, planToolbarOverflow, TOOLBAR_FOLD_ESTIMATE, TOOLBAR_FOLD_ORDER, TOOLBAR_TITLE_MIN } from "../toolbarOverflow"

const ALL: ToolbarFoldId[] = ["settings", "library", "summary", "view"]
const WIDTHS: Partial<Record<ToolbarFoldId, number>> = { settings: 90, library: 80, summary: 150, view: 240 }
const GAP = 8

function plan(available: number, shownWidth: number, folded: ToolbarFoldId[] = [], present: ToolbarFoldId[] = ALL, widths = WIDTHS) {
	return planToolbarOverflow({ available, shownWidth, gap: GAP, folded, present, widths })
}

describe("planToolbarOverflow (RB-32)", () => {
	it("folds nothing before the bar is measured (width 0, as in jsdom)", () => {
		expect(plan(0, 900)).toEqual({ folded: [], wrap: false })
		expect(plan(Number.NaN, 900)).toEqual({ folded: [], wrap: false })
	})

	it("folds nothing when everything fits", () => {
		expect(plan(900, 900)).toEqual({ folded: [], wrap: false })
		expect(plan(1200, 900)).toEqual({ folded: [], wrap: false })
	})

	it("folds the lowest priority first: Settings alone when 50px short", () => {
		expect(plan(850, 900).folded).toEqual(["settings"])
	})

	it("folds Settings then Library when 150px short", () => {
		expect(plan(750, 900).folded).toEqual(["settings", "library"])
	})

	it("skips an action that isn't there (no Post summary without a run)", () => {
		const present: ToolbarFoldId[] = ["settings", "library", "view"]
		expect(plan(600, 900, [], present).folded).toEqual(["settings", "library", "view"])
		expect(plan(600, 900, [], present).folded).not.toContain("summary")
	})

	it("uses a measured width over the estimate", () => {
		// 105px short: Settings measured at 120 (with its gap) covers it alone; its 92px estimate would not
		expect(plan(795, 900, [], ALL, { ...WIDTHS, settings: 120 }).folded).toEqual(["settings"])
		expect(plan(795, 900, [], ALL, {}).folded).toEqual(["settings", "library"])
		expect(TOOLBAR_FOLD_ESTIMATE.settings).toBeLessThan(100)
	})

	it("adds what is folded back into the row's width, so widening unfolds", () => {
		// folded Settings: the row now measures 900 - 98; with room for all of it, Settings comes back
		expect(plan(900, 802, ["settings"]).folded).toEqual([])
		// still short: it stays folded
		expect(plan(850, 802, ["settings"]).folded).toEqual(["settings"])
	})

	it("wraps only when even the actions that never fold don't fit", () => {
		const all = plan(300, 900)
		expect(all.folded).toEqual(["settings", "library", "summary", "view"])
		expect(all.wrap).toBe(true)
		// everything folded and the rest fits: no wrap
		expect(plan(400, 900).wrap).toBe(false)
	})

	it("never folds Dry run, Save, Launch, Cancel run or ⋯", () => {
		expect([...TOOLBAR_FOLD_ORDER]).toEqual(["settings", "library", "summary", "view"])
		for (const kept of ["dryrun", "dry-run", "save", "launch", "cancel", "cancel-run", "more"]) {
			expect(isToolbarFoldId(kept), kept).toBe(false)
		}
		expect(isToolbarFoldId("library")).toBe(true)
		expect(isToolbarFoldId(undefined)).toBe(false)
	})
})

// RB-32 review: the actions share their row with the title, so they are planned against what the title leaves at its
// minimum, never the whole header (planning against the header folded nothing at 1024px while the actions dropped
// under the title). The shapes below are a 1024px window: a header about 1000px wide (sidebar closed) or 620px (open).
describe("planToolbarLayout (RB-32)", () => {
	// Library 86, Settings 92, Post summary 160, the view segment 250, and Dry run, Save, Launch, ⋯ at 80 each
	const FOLD = { view: 250, library: 86, settings: 92, summary: 160 }
	const KIDS = [FOLD.view, FOLD.library, FOLD.settings, 80, 80, 80, FOLD.summary, 80]
	const layout = (headWidth: number, childWidths: number[] = KIDS, folded: ToolbarFoldId[] = []) =>
		planToolbarLayout({ headWidth, titleMin: TOOLBAR_TITLE_MIN, headGap: 12, childWidths, gap: GAP, folded, present: ALL, widths: FOLD })

	it("the title keeps at least 300px beside the actions", () => {
		expect(TOOLBAR_TITLE_MIN).toBe(300)
	})

	it("folds nothing before the header is measured (jsdom)", () => {
		expect(layout(0)).toEqual({ folded: [], wrap: false, stacked: false, available: 0 })
	})

	it("1000px header: plans against the 688px beside the title, so the low-priority actions fold and the row stays one", () => {
		// actions 908 + 7 gaps = 964 > 1000 - 300 - 12 = 688; the whole header (1000) would have folded nothing
		expect(planToolbarOverflow({ available: 1000, shownWidth: 964, gap: GAP, folded: [], present: ALL, widths: FOLD }).folded).toEqual([])
		const p = layout(1000)
		expect(p.available).toBe(688)
		expect(p.folded).toEqual(["settings", "library", "summary"])
		expect(p.stacked).toBe(false)
		expect(p.wrap).toBe(false)
	})

	it("a wide header folds nothing and a narrower one folds more, in order", () => {
		expect(layout(1400)).toEqual({ folded: [], wrap: false, stacked: false, available: 1088 })
		expect(layout(900).folded).toEqual(["settings", "library", "summary", "view"])
		expect(layout(1100).folded).toEqual(["settings", "library"])
	})

	it("stacks the title above the actions only when the actions that never fold don't fit beside it", () => {
		// the four that never fold: 4 x 80 + 3 gaps = 344; beside the title that needs a header of 300 + 12 + 344 = 656
		expect(layout(660).stacked).toBe(false)
		expect(layout(660).folded).toEqual(["settings", "library", "summary", "view"])
		const narrow = layout(620)
		expect(narrow.stacked).toBe(true)
		// a row of their own: planned against the full 620px, the view segment comes back
		expect(narrow.available).toBe(620)
		expect(narrow.folded).toEqual(["settings", "library", "summary"])
		expect(narrow.wrap).toBe(false)
	})

	it("the actions row wraps only when the never-folding actions don't fit the full header either", () => {
		expect(layout(350).wrap).toBe(false)
		const tiny = layout(330)
		expect(tiny.stacked).toBe(true)
		expect(tiny.wrap).toBe(true)
	})

	it("is stable: the plan for what is folded now is the same plan", () => {
		const first = layout(1000)
		// the bar re-renders without the folded actions; measuring again keeps the same plan
		const shown = [FOLD.view, 80, 80, 80, 80]
		expect(layout(1000, shown, first.folded)).toEqual(first)
	})
})
