// DE-2: cards that overlap once they are measured. Pure and Vue-free: the builder hands in each block's measured
// rectangle (Vue Flow's `dimensions`, the largest seen) and gets back push-only positions so no two cards come
// within OVERLAP_MARGIN of each other. Every output keyed by id is a Map, so a block id like "__proto__" is inert.

/** The gap two painted cards always keep (also the gap a terminal keeps from a block, at least). */
export const OVERLAP_MARGIN = 24
/** Cards whose main-axis starts are this close form one rank (a band) and shift together. */
export const BAND_SNAP = 40
/** The most moving resolver passes in one burst of size changes: a pass that changes sizes must converge. */
export const MAX_RESOLVE_PASSES = 4

/**
 * The canvas shows a block card at three levels of detail, by zoom (PlaybookNode): Detail at COMPACT_ZOOM and above
 * (the full card: what it does, its inputs, its result and action), Compact from OVERVIEW_ZOOM up to it (one row: the
 * name, one line, the status), Overview below (the name and the status only). Positions belong to the Detail card, the
 * box the layout and this resolver space cards by: a size measured below COMPACT_ZOOM is not the card's real size.
 */
export const COMPACT_ZOOM = 0.9
/** Below this zoom a card collapses to its overview (PlaybookNode's `overview`). */
export const OVERVIEW_ZOOM = 0.5

export type CardLevel = "detail" | "compact" | "overview"

/** A zoom that is a positive, finite number; anything else reads as 1 (the Detail level). */
function zoomOf(zoom: number | null | undefined): number {
	return typeof zoom === "number" && Number.isFinite(zoom) && zoom > 0 ? zoom : 1
}

/** The level of detail a card shows at `zoom`. */
export function cardLevel(zoom: number | null | undefined): CardLevel {
	const z = zoomOf(zoom)
	if (z >= COMPACT_ZOOM) return "detail"
	return z >= OVERVIEW_ZOOM ? "compact" : "overview"
}

/**
 * How much what sits on the canvas between the cards (connections, branch labels, the Start and End pills, ports)
 * grows below the Detail level, so it reads on screen as it does at 100%: 1 at COMPACT_ZOOM and above, else 1 / zoom,
 * at most CANVAS_SCALE_MAX.
 */
export const CANVAS_SCALE_MAX = 2
export function canvasScale(zoom: number | null | undefined): number {
	const z = zoomOf(zoom)
	if (z >= COMPACT_ZOOM) return 1
	return Math.floor(Math.min(CANVAS_SCALE_MAX, 1 / z) * 1000) / 1000
}

// DE-8: a zoomed-out card's name grows with a layout-affecting font size (never a CSS transform, which painted it
// over the neighbouring cards), so it wraps inside the card. Its scale is capped, and further limited so the name
// stays within OVERVIEW_NAME_MAX_LINES lines of the card's narrowest title column. Nothing is ever cut.
/** The largest overview name scale (the name is at most 2.2 × 13px, however far out the canvas zooms). */
export const OVERVIEW_NAME_MAX_SCALE = 2.2
/** A grown overview name stays within this many lines of the narrowest title column. */
export const OVERVIEW_NAME_MAX_LINES = 3
/** The Overview's title column, in px: the card's 304px less its two 1px lines and its 2 × 12px overview padding. */
export const OVERVIEW_NAME_COLUMN = 278
/** The card name's font size at full zoom, in px. */
export const NAME_FONT_PX = 13
/** The width of one character of the name, in em: the estimate the line limits are built on (the widest font it had). */
export const MONO_ADVANCE_EM = 0.62

// The Compact level: the card is one row (tile, name with one line under it, status), every size multiplied by one
// scale for the whole canvas, so the rows read alike and, on screen, as the board's 54px row: 1 / zoom, at most
// COMPACT_MAX_SCALE (past it the row would leave a card at its narrowest too little room for its name, so the type
// shrinks with the canvas instead, down to the Overview). A long name wraps; PlaybookNode fits the scale down only
// where the row would outgrow its Detail card (fitOverviewScale).
/** A card's width, in px, at every level. */
export const CARD_WIDTH = 304
/** The largest Compact scale: reached at about 67% zoom, where a 13px name still reads at 13px on screen. */
export const COMPACT_MAX_SCALE = 1.5

/**
 * The Compact row's scale at `zoom`: 1 outside the Compact range (and for a zoom that isn't a positive number), else
 * 1 / zoom, at most COMPACT_MAX_SCALE. Rounded down to 3 decimals.
 */
export function compactScale(zoom: number | null | undefined): number {
	if (cardLevel(zoom) !== "compact") return 1
	return Math.max(1, Math.floor(Math.min(COMPACT_MAX_SCALE, 1 / zoomOf(zoom)) * 1000) / 1000)
}

/**
 * The overview name's font scale at `zoom` for a name of `nameLength` characters: 1 at or above OVERVIEW_ZOOM (and
 * for a zoom that isn't a positive number), else 1 / zoom capped at OVERVIEW_NAME_MAX_SCALE, then lowered so the
 * name fits in OVERVIEW_NAME_MAX_LINES lines of the title column. Never below 1: a name too long for that wraps as it
 * does on the full card. Rounded down to 3 decimals, so the line limit holds after rounding.
 */
export function overviewNameScale(zoom: number | null | undefined, nameLength = 0): number {
	const z = zoomOf(zoom)
	if (z >= OVERVIEW_ZOOM) return 1
	let s = Math.min(OVERVIEW_NAME_MAX_SCALE, 1 / z)
	if (Number.isFinite(nameLength) && nameLength > 0) {
		const perLine = Math.ceil(nameLength / OVERVIEW_NAME_MAX_LINES)
		s = Math.min(s, Math.max(1, OVERVIEW_NAME_COLUMN / (NAME_FONT_PX * MONO_ADVANCE_EM * perLine)))
	}
	return Math.max(1, Math.floor(s * 1000) / 1000)
}

/** A fitted scale this close to 1 is 1: the chips go back inline and the head reads as on the full card. */
export const OVERVIEW_FIT_FLOOR = 1.05
/** Each fitting step lowers the scale by at least this much, so the fit always ends. */
const OVERVIEW_FIT_STEP = 0.05

/**
 * DE-8: the overview never makes a card taller than its full-size card, the box the layout and the overlap resolver
 * space cards by. Given the card's height in the overview at `scale` (`overviewH`), its last full-size height
 * (`fullH`) and the grown name's height (`nameH`), the scale to use next: unchanged when the card fits (or a height is
 * unknown: 0, as before any layout), else lowered in proportion to the overflow the name must give back (the name's
 * height grows with its font size), by at least OVERVIEW_FIT_STEP, and 1 once it reaches OVERVIEW_FIT_FLOOR. Never
 * below 1, never above `scale`; rounded down to 3 decimals. Nothing is cut: a name that still doesn't fit at 1 wraps
 * as on the full card (whose height already holds it).
 */
export function fitOverviewScale(scale: number, overviewH: number, fullH: number, nameH: number): number {
	const okNumber = (n: number) => Number.isFinite(n) && n > 0
	if (!okNumber(scale) || scale <= 1) return 1
	if (!okNumber(overviewH) || !okNumber(fullH) || overviewH <= fullH + 0.5) return scale
	const over = overviewH - fullH
	const ratio = okNumber(nameH) ? Math.max(0, (nameH - over) / nameH) : 0
	const next = Math.min(scale * ratio, scale - OVERVIEW_FIT_STEP)
	return next < OVERVIEW_FIT_FLOOR ? 1 : Math.floor(next * 1000) / 1000
}

export interface Box {
	w: number
	h: number
}
export interface Rect {
	id: string
	x: number
	y: number
	w: number
	h: number
}

/** Whether two rectangles come within `margin` of each other. A gap of exactly `margin` is no overlap. */
export function rectsOverlap(a: Rect, b: Rect, margin = OVERLAP_MARGIN): boolean {
	return a.x < b.x + b.w + margin && b.x < a.x + a.w + margin && a.y < b.y + b.h + margin && b.y < a.y + a.h + margin
}

/** Every pair of ids whose rectangles overlap (with the margin). */
export function overlappingPairs(rects: readonly Rect[], margin = OVERLAP_MARGIN): [string, string][] {
	const out: [string, string][] = []
	for (let i = 0; i < rects.length; i++) {
		for (let j = i + 1; j < rects.length; j++) {
			if (rectsOverlap(rects[i], rects[j], margin)) out.push([rects[i].id, rects[j].id])
		}
	}
	return out
}

/** One key for a pair of ids, whichever comes first. */
function pairKey(a: string, b: string): string {
	return JSON.stringify(a < b ? [a, b] : [b, a])
}

/** How far two cards run into each other along y: 0 when they are apart, or only side by side. */
function depthOf(a: Rect, b: Rect): number {
	return rectsOverlap(a, b, 0) ? Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y) : 0
}

/** The pairs of cards painted one over the other right now, each with how far (`clearGrown` never lets a zoom add to it). */
export function overlapDepths(rects: readonly Rect[]): Map<string, number> {
	const out = new Map<string, number>()
	for (const [i, a] of rects.entries()) {
		for (const b of rects.slice(i + 1)) {
			const depth = depthOf(a, b)
			if (depth > 0) out.set(pairKey(a.id, b.id), depth)
		}
	}
	return out
}

/**
 * Clears the overlaps the zoom made. A card keeps its width at every level of detail but not its height, so a card that
 * grows can only run into one below it: that one moves down, `margin` clear, and so on under it. `kept` holds the
 * overlaps there were when the analyst last placed a block (overlapDepths): theirs, so they stay, but a zoom never
 * makes them deeper. A card nothing runs into doesn't move, however close it is. Terminates: a card is placed once and
 * only ever goes down.
 */
export function clearGrown(
	rects: readonly Rect[],
	kept: ReadonlyMap<string, number>,
	margin = OVERLAP_MARGIN
): { positions: Map<string, { x: number; y: number }>; moved: string[] } {
	const positions = new Map<string, { x: number; y: number }>()
	for (const r of rects) positions.set(r.id, { x: r.x, y: r.y })
	const moved: string[] = []
	const placed: Rect[] = []
	for (const r of [...rects].sort((a, b) => a.y - b.y || a.x - b.x || (a.id < b.id ? -1 : 1))) {
		const card = { ...r }
		const allowed = (p: Rect) => kept.get(pairKey(p.id, card.id)) ?? 0
		for (let guard = 0; guard <= placed.length; guard++) {
			// (a pixel over is a rounded size, not a zoom's doing)
			const hit = placed.find(p => depthOf(p, card) > (allowed(p) ? allowed(p) + 1 : 0))
			if (!hit) break
			const y = Math.ceil(hit.y + hit.h + (allowed(hit) ? -allowed(hit) : margin))
			if (y <= card.y) break
			card.y = y
		}
		placed.push(card)
		if (card.y !== r.y) {
			positions.set(card.id, { x: card.x, y: card.y })
			moved.push(card.id)
		}
	}
	return { positions, moved }
}

/** A rectangle in flow terms: `main` runs along the graph direction (y top-down, x left-right), `cross` across it. */
interface Work {
	id: string
	main: number
	cross: number
	ml: number
	cl: number
	moved: boolean
}

function workOverlap(a: Work, b: Work, margin: number): boolean {
	return a.main < b.main + b.ml + margin && b.main < a.main + a.ml + margin && a.cross < b.cross + b.cl + margin && b.cross < a.cross + a.cl + margin
}

function crossOverlap(a: Work, b: Work, margin: number): boolean {
	return a.cross < b.cross + b.cl + margin && b.cross < a.cross + a.cl + margin
}

/**
 * Pushes measured cards apart so none overlap, and says which moved.
 *
 * Push-only and direction-aware: along the graph direction (down in TB, right in LR) a colliding rank (cards whose
 * starts are within `snap`) moves as one band, so auto-arranged ranks stay aligned; inside a rank a card that
 * collides with a sibling moves across (right in TB, down in LR). Nothing ever moves left or up. A set with no
 * overlaps is returned unchanged (the exact input positions, `moved: []`), so running it again moves nothing.
 * It terminates: every card is placed once, against cards already placed that never move again, and each push
 * takes it past the card it hit for good (its coordinates only grow).
 */
export function spreadMeasured(
	rects: readonly Rect[],
	opts: { direction: "TB" | "LR"; margin?: number; snap?: number }
): { positions: Map<string, { x: number; y: number }>; moved: string[] } {
	const margin = opts.margin ?? OVERLAP_MARGIN
	const snap = opts.snap ?? BAND_SNAP
	const positions = new Map<string, { x: number; y: number }>()
	for (const r of rects) positions.set(r.id, { x: r.x, y: r.y })
	if (!overlappingPairs(rects, margin).length) return { positions, moved: [] }

	const lr = opts.direction === "LR"
	const work: Work[] = rects.map(r => ({
		id: r.id,
		main: lr ? r.x : r.y,
		cross: lr ? r.y : r.x,
		ml: lr ? r.w : r.h,
		cl: lr ? r.h : r.w,
		moved: false
	}))
	const sorted = [...work].sort((a, b) => a.main - b.main || a.cross - b.cross || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
	const bands: Work[][] = []
	for (const w of sorted) {
		const band = bands[bands.length - 1]
		if (band && w.main - band[0].main <= snap) band.push(w)
		else bands.push([w])
	}

	const placed: Work[] = []
	for (const band of bands) {
		// (3) the whole rank moves along the flow by the most any of its cards needs to clear what is placed
		let delta = 0
		for (const b of band) {
			for (const a of placed) {
				if (crossOverlap(a, b, margin)) delta = Math.max(delta, a.main + a.ml + margin - b.main)
			}
		}
		if (delta > 0) {
			for (const b of band) {
				b.main = Math.ceil(b.main + delta)
				b.moved = true
			}
		}
		// (4) inside the rank, a card that collides with a sibling before it moves across, past it
		const byCross = [...band].sort((a, b) => a.cross - b.cross || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
		for (let i = 0; i < byCross.length; i++) {
			const card = byCross[i]
			for (let guard = 0; guard <= i; guard++) {
				let hit: Work | null = null
				for (let j = 0; j < i && !hit; j++) {
					if (workOverlap(card, byCross[j], margin)) hit = byCross[j]
				}
				if (!hit) break
				card.cross = Math.ceil(hit.cross + hit.cl + margin)
				card.moved = true
			}
		}
		// (5) safety sweep: anything still touching a placed card moves along the flow, past it
		for (const card of byCross) {
			for (let guard = 0; guard <= placed.length; guard++) {
				const hit = placed.find(q => workOverlap(card, q, margin))
				if (!hit) break
				card.main = Math.ceil(hit.main + hit.ml + margin)
				card.moved = true
			}
			placed.push(card)
		}
	}

	const moved: string[] = []
	for (const w of work) {
		if (!w.moved) continue
		const before = positions.get(w.id)
		const next = lr ? { x: w.main, y: w.cross } : { x: w.cross, y: w.main }
		if (before && (before.x !== next.x || before.y !== next.y)) {
			positions.set(w.id, next)
			moved.push(w.id)
		}
	}
	return { positions, moved }
}

/**
 * Grows each entry of `memo` to the largest width and height measured for it. A size that isn't a positive,
 * finite number (a hidden canvas measures 0) is ignored. Returns whether any entry grew.
 */
export function mergeBoxes(memo: Map<string, Box>, measured: Iterable<[string, Box]>): boolean {
	let grew = false
	for (const [id, box] of measured) {
		if (!Number.isFinite(box.w) || !Number.isFinite(box.h) || box.w <= 0 || box.h <= 0) continue
		const prev = memo.get(id)
		if (!prev) {
			memo.set(id, { w: box.w, h: box.h })
			grew = true
		} else if (box.w > prev.w || box.h > prev.h) {
			memo.set(id, { w: Math.max(prev.w, box.w), h: Math.max(prev.h, box.h) })
			grew = true
		}
	}
	return grew
}

export type ResolveMode = "saved" | "view" | "none"

/**
 * When the resolver may move blocks: with a run on the canvas, on a template load or a pristine template ("view":
 * never an edit), on a saved playbook's load pass ("saved": it may mark it dirty and says so), else never ("none":
 * plain editing: only what the zoom laid one over the other is cleared, clearGrown). A run outranks an armed "saved" check: what its results grew is a view
 * correction, never a fix to the stored layout.
 */
export function resolveMode(s: { loadPass: "saved" | "view" | null; runOnCanvas: boolean; kind: string; dirty: boolean }): ResolveMode {
	if (s.runOnCanvas) return "view"
	if (s.loadPass === "saved") return "saved"
	if (s.loadPass === "view") return "view"
	if (s.kind === "template" && !s.dirty) return "view"
	return "none"
}

/** Whether the viewport is still where the last fit left it (half a pixel, a thousandth of zoom). */
export function sameViewport(
	a: { x: number; y: number; zoom: number } | null | undefined,
	b: { x: number; y: number; zoom: number } | null | undefined
): boolean {
	if (!a || !b) return false
	return Math.abs(a.x - b.x) <= 0.5 && Math.abs(a.y - b.y) <= 0.5 && Math.abs(a.zoom - b.zoom) <= 0.001
}
