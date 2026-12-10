// RB-32: the top bar's priority overflow, as pure arithmetic (no DOM here). TopBar measures its own width (a
// ResizeObserver on the bar, never the window's) and the widths of its actions; this decides which of them fold into
// the ⋯ menu, lowest priority first, so the actions stay on one row and nothing wraps alone onto a row of its own.
// Dry run, Save, Launch, Cancel run and ⋯ never fold: they are not in the order below. When even they don't fit
// (a bar narrower than about 400px), `wrap` lets the actions take a second row rather than being cut.
// planToolbarLayout (below) is what TopBar calls: it plans against the width the title leaves beside the actions, and
// puts the title on a row of its own only when the actions that never fold don't fit beside it.

/** What may fold into ⋯, lowest priority first: Settings, then Library, Post summary, then the Editor/Apps/Approvals segment. */
export const TOOLBAR_FOLD_ORDER = ["settings", "library", "summary", "view"] as const

export type ToolbarFoldId = (typeof TOOLBAR_FOLD_ORDER)[number]

/** Each foldable action's width before it has been measured once (it is measured, then cached, while shown). */
export const TOOLBAR_FOLD_ESTIMATE: Record<ToolbarFoldId, number> = { settings: 92, library: 86, summary: 160, view: 250 }

export function isToolbarFoldId(v: unknown): v is ToolbarFoldId {
	return typeof v === "string" && (TOOLBAR_FOLD_ORDER as readonly string[]).includes(v)
}

export interface ToolbarOverflowInput {
	/** The width the actions may take: the bar's content width. 0 (unmeasured, or jsdom) folds nothing. */
	available: number
	/** The actions row as it is now: the widths of its shown children plus the gaps between them. */
	shownWidth: number
	/** The gap between two actions. */
	gap: number
	/** What is folded now (not in `shownWidth`). */
	folded: readonly ToolbarFoldId[]
	/** The foldable actions that exist now (Post summary only while a summary can be posted or was). */
	present: readonly ToolbarFoldId[]
	/** Measured widths, when known; the estimate otherwise. */
	widths: Partial<Record<ToolbarFoldId, number>>
}

export interface ToolbarOverflowPlan {
	/** What to fold, in fold order. */
	folded: ToolbarFoldId[]
	/** True when even the actions that never fold don't fit: the row may wrap. */
	wrap: boolean
}

export function planToolbarOverflow(i: ToolbarOverflowInput): ToolbarOverflowPlan {
	if (!(i.available > 0)) return { folded: [], wrap: false }
	const width = (id: ToolbarFoldId) => i.widths[id] ?? TOOLBAR_FOLD_ESTIMATE[id]
	const present = new Set(i.present)
	// the row's natural width with everything shown: what is folded now comes back in
	let need = i.shownWidth
	for (const id of i.folded) {
		if (present.has(id)) need += width(id) + i.gap
	}
	const folded: ToolbarFoldId[] = []
	for (const id of TOOLBAR_FOLD_ORDER) {
		if (need <= i.available + 0.5) break
		if (!present.has(id)) continue
		folded.push(id)
		need -= width(id) + i.gap
	}
	return { folded, wrap: need > i.available + 0.5 }
}

/**
 * The narrowest the title (the app name, the source chip, the playbook name and its chips) gets beside the actions: room
 * for the app name and the source chip on one line and the name (its 160px minimum) with the unsaved marker on the next.
 * Below that it never shrinks; the name wraps inside it instead (never cut).
 */
export const TOOLBAR_TITLE_MIN = 300

export interface ToolbarLayoutInput {
	/** The header's content width (its padding left out), read from the header itself. 0 (unmeasured, jsdom) folds nothing. */
	headWidth: number
	/** The title's minimum width beside the actions (TOOLBAR_TITLE_MIN). */
	titleMin: number
	/** The gap between the title and the actions. */
	headGap: number
	/** The widths of the actions row's shown children, in order. */
	childWidths: readonly number[]
	/** The gap between two actions. */
	gap: number
	folded: readonly ToolbarFoldId[]
	present: readonly ToolbarFoldId[]
	widths: Partial<Record<ToolbarFoldId, number>>
}

export interface ToolbarLayoutPlan extends ToolbarOverflowPlan {
	/**
	 * True when the actions that never fold (Dry run, Save, Launch, Cancel run, ⋯) don't fit beside the title at its
	 * minimum: the title then takes its own row and the actions the full width of the next. This is the stated narrow
	 * width: a header narrower than the title's minimum + the gap + those actions (about 620px with no run open).
	 */
	stacked: boolean
	/** The width the actions were planned against: beside the title, or the full header when stacked. */
	available: number
}

/**
 * The top bar's layout from its measurements, as pure arithmetic. The actions get what the title leaves at its minimum,
 * not the whole header: the title shares their row, so planning against the header's full width would fold nothing
 * while the actions dropped under the title. Folding comes first; only when even the actions that never fold don't fit
 * beside the title does the bar take a second row (stacked), and only when they don't fit the full width either may
 * the actions row itself wrap.
 */
export function planToolbarLayout(i: ToolbarLayoutInput): ToolbarLayoutPlan {
	if (!(i.headWidth > 0)) return { folded: [], wrap: false, stacked: false, available: 0 }
	const n = i.childWidths.length
	const shownWidth = i.childWidths.reduce((sum, w) => sum + w, 0) + i.gap * Math.max(0, n - 1)
	const base = { shownWidth, gap: i.gap, folded: i.folded, present: i.present, widths: i.widths }
	const beside = i.headWidth - i.titleMin - i.headGap
	if (beside > 0) {
		const plan = planToolbarOverflow({ ...base, available: beside })
		if (!plan.wrap) return { ...plan, stacked: false, available: beside }
	}
	const plan = planToolbarOverflow({ ...base, available: i.headWidth })
	return { ...plan, stacked: true, available: i.headWidth }
}

/**
 * RB-41: below this header width the app's name ("Playbooks") is kept for screen readers only, so the title's row
 * (the icon, the source chip, the playbook's name and Unsaved changes) wraps less on a laptop. The name is never cut.
 */
export const TITLE_APP_NAME_MIN_HEAD = 1100

/** Whether the app's name is shown on a header `headWidth` px wide (0 or less: not measured yet, shown). */
export function showAppName(headWidth: number): boolean {
	return !(headWidth > 0) || headWidth >= TITLE_APP_NAME_MIN_HEAD
}
