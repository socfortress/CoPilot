/**
 * PB-4: fitting the canvas to its blocks, inside the part of the canvas the analyst can actually see. Pure, no DOM.
 *
 * Vue Flow's own fitView centres the graph on the whole canvas element. An open overlay pane (the Build or Data pane
 * floating over a 701-1279px window, ResizablePane's `.rb-pane-float`) covers part of that element, so a fit centred
 * on the whole canvas left blocks under the pane. And a large graph fitted whole drops below the zoom at which a card
 * can be read; the fit after a load keeps a readable zoom and shows the graph from its start instead (the toolbar's
 * Fit and Shift+1 still show every block).
 */
import type { PaneState } from "./workspace"
import { OVERVIEW_ZOOM } from "./overlap"
import { CANVAS_MIN, OVERLAY_GAP, RAIL_WIDTH } from "./workspace"

/** The margin around the graph, as a share of its size (Vue Flow's fitView padding). */
export const FIT_PADDING = 0.15
/** A fit never zooms in past 100%: a two-block playbook is shown at its real size. */
export const FIT_MAX_ZOOM = 1
/** The gap left before a graph too large to fit, when it is shown from its start. */
export const FIT_EDGE = 24
/** The longest a load waits for its cards to be measured before it fits anyway. */
export const FIT_DEADLINE_MS = 2500
/** The lowest zoom a fit after a load uses when it can: the zoom at which a card shows its full layout. */
export const READABLE_FIT_ZOOM = OVERVIEW_ZOOM
/**
 * #1473: the zoom a playbook too large to fit readably opens at, its Start block centred at the top (it used to open
 * at the readable floor on the graph's top-left corner, which a wide tree leaves empty, so the analyst had to look for
 * the blocks).
 */
export const LOAD_START_ZOOM = 0.7
/** The gap above the Start block when a large playbook opens on it. */
export const LOAD_START_TOP = 48

export interface Insets {
	left: number
	right: number
}
export interface Rect {
	x: number
	y: number
	w: number
	h: number
}
export interface Viewport {
	x: number
	y: number
	zoom: number
}

/**
 * How much of the canvas each open overlay pane covers, from that canvas edge. An overlay sits RAIL_WIDTH from the
 * workspace's edge and nothing else is rendered on its side, so the canvas starts at that edge: it covers RAIL_WIDTH
 * plus its width (at most the canvas less RAIL_WIDTH and OVERLAY_GAP, its own max-width). A docked pane or a rail sits
 * beside the canvas and covers nothing; a sheet or the maximized Data pane hides the canvas altogether (nothing to fit
 * around). When too little would be left visible, the whole canvas is used.
 */
export function visibleInsets(o: { leftState: PaneState; rightState: PaneState; leftWidth: number; rightWidth: number; canvasWidth: number }): Insets {
	const cap = Math.max(0, o.canvasWidth - RAIL_WIDTH - OVERLAY_GAP)
	const cover = (state: PaneState, width: number) => (state === "overlay" ? RAIL_WIDTH + Math.min(Math.max(0, width), cap) : 0)
	const left = cover(o.leftState, o.leftWidth)
	const right = cover(o.rightState, o.rightWidth)
	if (o.canvasWidth - left - right < CANVAS_MIN) return { left: 0, right: 0 }
	return { left, right }
}

/** The box around every measured block (zero-size ones, not yet painted, are left out); null when there is none. */
export function boundsOf(rects: readonly Rect[]): Rect | null {
	let minX = Infinity
	let minY = Infinity
	let maxX = -Infinity
	let maxY = -Infinity
	for (const r of rects) {
		if (!(r.w > 0 && r.h > 0)) continue
		minX = Math.min(minX, r.x)
		minY = Math.min(minY, r.y)
		maxX = Math.max(maxX, r.x + r.w)
		maxY = Math.max(maxY, r.y + r.h)
	}
	if (minX === Infinity) return null
	return { x: minX, y: minY, w: maxX - minX, h: maxY - minY }
}

/**
 * The viewport that fits `bounds` into the visible part of a `width` x `height` canvas (`insets` from its sides): the
 * largest zoom within [minZoom, maxZoom] at which the padded graph fits, raised to `readableZoom` when given and higher.
 * On each axis the graph is centred in the visible area when it fits there at that zoom, else shown from its start
 * (left or top edge, FIT_EDGE in). Null when the canvas has no size or there is nothing to fit. `direction` documents the
 * flow; a graph always starts at its left / top.
 */
export function fitViewport(o: {
	bounds: Rect | null
	width: number
	height: number
	insets: Insets
	padding: number
	minZoom: number
	maxZoom: number
	readableZoom?: number
	direction?: "TB" | "LR"
	/**
	 * The Start block: a graph too large to fit is opened on it (centred across the flow, at its start along it), not
	 * on the graph's corner.
	 */
	anchor?: Rect | null
}): Viewport | null {
	const { bounds, width, height, insets } = o
	if (!bounds || !(width > 0) || !(height > 0)) return null
	const availW = width - insets.left - insets.right
	if (!(availW > 0)) return null
	const pad = 1 + Math.max(0, o.padding)
	const bw = Math.max(bounds.w, 1)
	const bh = Math.max(bounds.h, 1)
	const fit = Math.min(availW / (bw * pad), height / (bh * pad))
	let zoom = Math.min(Math.max(fit, o.minZoom), o.maxZoom)
	if (o.readableZoom !== undefined && zoom < o.readableZoom) zoom = Math.min(o.readableZoom, o.maxZoom)
	const a = o.anchor
	const lr = o.direction === "LR"
	let x: number
	if (bounds.w * zoom <= availW) x = insets.left + (availW - bounds.w * zoom) / 2 - bounds.x * zoom
	else if (a && !lr) x = insets.left + availW / 2 - (a.x + a.w / 2) * zoom
	else if (a) x = insets.left + LOAD_START_TOP - a.x * zoom
	else x = insets.left + FIT_EDGE - bounds.x * zoom
	let y: number
	if (bounds.h * zoom <= height) y = (height - bounds.h * zoom) / 2 - bounds.y * zoom
	else if (a && !lr) y = LOAD_START_TOP - a.y * zoom
	else if (a) y = height / 2 - (a.y + a.h / 2) * zoom
	else y = FIT_EDGE - bounds.y * zoom
	return { x, y, zoom }
}
