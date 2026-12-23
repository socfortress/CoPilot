// The expanded run's flow map (RunFlowMap.vue): the playbook's graph drawn small, from the canvas positions. Pure
// geometry: every block is a box centred where its card's centre is on the canvas, scaled to fit the column (each
// axis by its own factor: a map, not a miniature); Start and End sit just outside the blocks; an edge is an elbow
// from its source's foot to its target's head. The map always flows down, as its column does: a canvas laid out left
// to right is turned (its columns become rows), or a long playbook would run off the column's side.

export interface MapNode {
	id: string
	x: number
	y: number
	/** Start or End: a small pill, never a step. */
	terminal?: "start" | "end" | null
}

export interface MapEdge {
	id: string
	source: string
	target: string
}

export interface MapBox {
	id: string
	terminal: "start" | "end" | null
	/** Top-left corner and size on the map, px. */
	x: number
	y: number
	w: number
	h: number
}

export interface MapPath {
	id: string
	d: string
}

export interface MapLayout {
	width: number
	height: number
	/** The factor from canvas to map on each axis. */
	scaleX: number
	scaleY: number
	boxes: MapBox[]
	paths: MapPath[]
}

/** A card's size on the canvas, about (cards grow with their text; only the centre matters here). */
export const CANVAS_CARD = { w: 280, h: 100 }
/** A Start / End pill's size on the canvas, about. */
export const CANVAS_TERMINAL = { w: 120, h: 44 }
/** The map never draws the graph larger than half its canvas size (the board's scale). */
export const MAP_MAX_SCALE = 0.5
/** The gap kept between two neighbouring boxes: the map is never scaled so small that they touch (it scrolls instead). */
export const MAP_GAP = 6
/** A block's box on the map: wide enough for its step number and its state icon. */
export const MAP_BOX = { minW: 44, maxW: 64, h: 24 }
/** A Start / End pill on the map. */
export const MAP_TERMINAL = { w: 30, h: 20 }
export const MAP_PAD = 12

function clamp(v: number, lo: number, hi: number): number {
	return Math.min(hi, Math.max(lo, v))
}

/** An elbow with rounded corners from (x1, y1) down to (x2, y2); a straight line when they share an axis. */
function elbow(x1: number, y1: number, x2: number, y2: number): string {
	const r1 = (v: number) => Math.round(v * 10) / 10
	// boxes sit on whole pixels, so two in line can be a pixel off: still one straight line
	if (Math.abs(x1 - x2) < 2) return `M${r1(x2)} ${r1(y1)}L${r1(x2)} ${r1(y2)}`
	if (y2 <= y1) return `M${r1(x1)} ${r1(y1)}L${r1(x2)} ${r1(y2)}`
	const mid = (y1 + y2) / 2
	const r = Math.min(6, Math.abs(x2 - x1) / 2, (y2 - y1) / 2)
	const d = x2 > x1 ? 1 : -1
	return `M${r1(x1)} ${r1(y1)}V${r1(mid - r)}Q${r1(x1)} ${r1(mid)} ${r1(x1 + d * r)} ${r1(mid)}H${r1(x2 - d * r)}Q${r1(x2)} ${r1(mid)} ${r1(x2)} ${r1(mid + r)}V${r1(y2)}`
}

/**
 * The map of a graph inside a column `availW` wide: each axis as large as fits that width and `maxH` (never above
 * MAP_MAX_SCALE), never so small that two blocks' boxes would touch (then `width` / `height` exceed the box, and the
 * map scrolls). Start and End sit right above the first block and right under the last. A graph narrower than the
 * column is centred in it. `direction` is the canvas's: an "LR" one is turned so that it flows down.
 */
export function flowMapLayout(
	nodes: readonly MapNode[],
	edges: readonly MapEdge[],
	opts: { availW: number; maxH: number; direction?: "TB" | "LR" }
): MapLayout {
	const availW = Math.max(120, opts.availW)
	if (!nodes.length) return { width: availW, height: 0, scaleX: MAP_MAX_SCALE, scaleY: MAP_MAX_SCALE, boxes: [], paths: [] }
	const turned = opts.direction === "LR"
	const centres = nodes.map(n => {
		const size = n.terminal ? CANVAS_TERMINAL : CANVAS_CARD
		const cx = n.x + size.w / 2
		const cy = n.y + size.h / 2
		return turned ? { n, cx: cy, cy: cx } : { n, cx, cy }
	})
	const blocks = centres.filter(c => !c.n.terminal)
	// the factors come from the blocks (Start and End are placed beside them below); a canvas without blocks from all
	const spanOf = blocks.length ? blocks : centres
	const minX = Math.min(...spanOf.map(c => c.cx))
	const maxX = Math.max(...spanOf.map(c => c.cx))
	const minY = Math.min(...spanOf.map(c => c.cy))
	const maxY = Math.max(...spanOf.map(c => c.cy))
	const spanX = maxX - minX
	const spanY = maxY - minY
	// the room the blocks have: the box less its padding, one box, and Start and End along the flow
	const terminals = blocks.length ? centres.length - blocks.length : 0
	const roomX = Math.max(1, availW - 2 * MAP_PAD - MAP_BOX.maxW)
	const roomY = Math.max(1, opts.maxH - 2 * MAP_PAD - MAP_BOX.h - terminals * (MAP_TERMINAL.h + MAP_GAP))
	const fitX = Math.min(MAP_MAX_SCALE, spanX > 0 ? roomX / spanX : MAP_MAX_SCALE)
	const fitY = Math.min(MAP_MAX_SCALE, spanY > 0 ? roomY / spanY : MAP_MAX_SCALE)
	// The factors grow from the fit until every two blocks stay apart on one axis at least. Blocks in line (one row,
	// one column) have a single axis to part on; any other pair then takes the axis that has to grow the least.
	let curX = fitX
	let curY = fitY
	const loose: { needX: number; needY: number }[] = []
	for (let i = 0; i < blocks.length; i++) {
		for (let j = i + 1; j < blocks.length; j++) {
			const dx = Math.abs(blocks[i].cx - blocks[j].cx)
			const dy = Math.abs(blocks[i].cy - blocks[j].cy)
			if (dx === 0 && dy === 0) continue
			const needX = dx > 0 ? (MAP_BOX.minW + MAP_GAP) / dx : Infinity
			const needY = dy > 0 ? (MAP_BOX.h + MAP_GAP) / dy : Infinity
			if (dx === 0) curY = Math.max(curY, needY)
			else if (dy === 0) curX = Math.max(curX, needX)
			else loose.push({ needX, needY })
		}
	}
	for (const { needX, needY } of loose) {
		if (needX <= curX || needY <= curY) continue
		if (needX / curX <= needY / curY) curX = needX
		else curY = needY
	}
	const scaleX = Math.min(MAP_MAX_SCALE, curX)
	const scaleY = Math.min(MAP_MAX_SCALE, curY)
	const boxW = clamp(CANVAS_CARD.w * scaleX, MAP_BOX.minW, MAP_BOX.maxW)
	// every box around its centre, in map units from the graph's own corner
	const raw = centres.map(({ n, cx, cy }) => {
		const w = n.terminal ? MAP_TERMINAL.w : boxW
		const h = n.terminal ? MAP_TERMINAL.h : MAP_BOX.h
		return { id: n.id, terminal: n.terminal ?? null, x: (cx - minX) * scaleX - w / 2, y: (cy - minY) * scaleY - h / 2, w, h }
	})
	// Start sits right above the first block and End right under the last, whatever the canvas gap, each over the middle
	// of the blocks it joins (a card's real size, unknown here, would leave it a little off their line)
	const blockBoxes = raw.filter(b => !b.terminal)
	if (blockBoxes.length) {
		const lead = Math.min(...blockBoxes.map(b => b.y))
		const tail = Math.max(...blockBoxes.map(b => b.y + b.h))
		const middle = new Map(blockBoxes.map(b => [b.id, b.x + b.w / 2]))
		for (const b of raw) {
			if (!b.terminal) continue
			b.y = b.terminal === "start" ? lead - MAP_GAP - b.h : tail + MAP_GAP
			const joined = edges.flatMap(e => middle.get(e.source === b.id ? e.target : e.target === b.id ? e.source : "") ?? [])
			if (joined.length) b.x = (Math.min(...joined) + Math.max(...joined)) / 2 - b.w / 2
		}
	}
	const left = Math.min(...raw.map(b => b.x))
	const top = Math.min(...raw.map(b => b.y))
	const contentW = Math.max(...raw.map(b => b.x + b.w)) - left + 2 * MAP_PAD
	const height = Math.max(...raw.map(b => b.y + b.h)) - top + 2 * MAP_PAD
	const width = Math.max(availW, contentW)
	const offX = (width - contentW) / 2 + MAP_PAD - left
	const offY = MAP_PAD - top
	const boxes: MapBox[] = raw.map(b => ({ id: b.id, terminal: b.terminal, x: Math.round(b.x + offX), y: Math.round(b.y + offY), w: Math.round(b.w), h: b.h }))
	const byId = new Map(boxes.map(b => [b.id, b]))
	const paths: MapPath[] = []
	for (const e of edges) {
		const a = byId.get(e.source)
		const b = byId.get(e.target)
		if (!a || !b || a === b) continue
		paths.push({ id: e.id, d: elbow(a.x + a.w / 2, a.y + a.h, b.x + b.w / 2, b.y) })
	}
	return { width: Math.round(width), height: Math.round(height), scaleX, scaleY, boxes, paths }
}
