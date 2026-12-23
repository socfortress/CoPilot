// Auto-arrange for the Response Builder canvas (D12, SOAR_BUILDER_DESIGN.md section 8.2), as pure functions
// (no Vue, no I/O). Blocks are ranked by their run order — the SAME dependency the backend executor peels by
// (`_dependency_map` + the wave loop in executor.py) — reproduced here in TypeScript so the drawn layout reads
// the way the flow runs. A block always lands in a later rank than every block it depends on, even when no
// flow edge is drawn (a binding to another block's output is a dependency too), so the layout can never imply
// a run order the engine won't follow. A cycle is guarded (its nodes land in one final rank, flagged) rather
// than looping forever.
import type { LayoutDirection } from "./graphView"
import { anyOverlap, CARD_BOX } from "./blockView"
import { dependencyIds } from "./graphView"

/** The box a card is assumed to take when its real size has not been measured: 304px wide, its name on two lines. */
export const DEFAULT_NODE_SIZE = { w: 304, h: 100 }
/** Row/card gaps per direction: top-to-bottom stacks ranks as rows; left-to-right stacks them as columns. */
export const GAPS = { TB: { row: 64, card: 32 }, LR: { col: 96, row: 32 } }

/** A node the layout reads: its id, its input bindings and its for-each source (the dependency-bearing fields). */
export interface LayoutNode {
	id: string
	data?: {
		bindings?: Record<string, unknown> | null
		foreach?: { node?: string | null } | null
	} | null
}
/** An edge the layout reads: only its two ends (its branch does not change run order). */
export interface LayoutEdge {
	source: string
	target: string
}
interface Size {
	w: number
	h: number
}
export interface PlaceOptions {
	direction?: LayoutDirection
	sizes?: Map<string, Size>
}
export interface RankResult {
	ranks: Map<string, number>
	cyclic: Set<string>
	maxRank: number
}
export interface ArrangeResult {
	positions: Record<string, { x: number; y: number }>
	ranks: Map<string, number>
	order: Map<number, string[]>
	cyclic: Set<string>
	maxRank: number
}

/**
 * For each node, the set of node ids it must run after — its NodeRef / for-each sources plus its incoming
 * edge sources, both filtered to nodes still in the graph and never the node itself. This mirrors the
 * executor's `_dependency_map` exactly, so the ranks below equal its run waves.
 */
export function dependencies(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[]): Map<string, Set<string>> {
	const ids = new Set(nodes.map(n => n.id))
	const deps = new Map<string, Set<string>>()
	for (const n of nodes) deps.set(n.id, new Set<string>())
	for (const n of nodes) {
		const set = deps.get(n.id)
		if (!set) continue
		for (const dep of dependencyIds(n)) {
			if (dep !== n.id && ids.has(dep)) set.add(dep)
		}
	}
	for (const e of edges) {
		const set = deps.get(e.target)
		if (set && ids.has(e.source) && e.source !== e.target) set.add(e.source)
	}
	return deps
}

/**
 * Longest-path ranks by peeling the dependency graph wave by wave (exactly the executor's loop): the nodes
 * whose dependencies are all placed get the next rank (a root is rank 0). When no node is ready the rest are a
 * cycle: they land in one final rank and are flagged, so the function always terminates. A node's rank is
 * `max(dependency rank) + 1`, which equals the executor's wave index for that node.
 */
export function rankNodes(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[]): RankResult {
	const deps = dependencies(nodes, edges)
	const ranks = new Map<string, number>()
	const cyclic = new Set<string>()
	const done = new Set<string>()
	let remaining = nodes.map(n => n.id)
	let maxRank = -1
	while (remaining.length) {
		const ready = remaining.filter(id => {
			const d = deps.get(id)
			return !d || [...d].every(dep => done.has(dep))
		})
		if (!ready.length) {
			const finalRank = maxRank + 1
			for (const id of [...remaining].sort()) {
				ranks.set(id, finalRank)
				cyclic.add(id)
			}
			maxRank = Math.max(maxRank, finalRank)
			break
		}
		for (const id of ready) {
			let r = 0
			for (const dep of deps.get(id) ?? []) r = Math.max(r, (ranks.get(dep) ?? 0) + 1)
			ranks.set(id, r)
			maxRank = Math.max(maxRank, r)
			done.add(id)
		}
		remaining = remaining.filter(id => !done.has(id))
	}
	return { ranks, cyclic, maxRank: maxRank < 0 ? 0 : maxRank }
}

function groupByRank(nodeIds: readonly string[], ranks: Map<string, number>): Map<number, string[]> {
	const byRank = new Map<number, string[]>()
	for (const id of nodeIds) {
		const r = ranks.get(id)
		if (r === undefined) continue
		const row = byRank.get(r)
		if (row) row.push(id)
		else byRank.set(r, [id])
	}
	return byRank
}

/** A stable sort by a numeric key: equal keys keep their input order (ties never reshuffle). */
function stableSortByKey(ids: string[], keyOf: (id: string, index: number) => number): string[] {
	return ids
		.map((id, index) => ({ id, index, key: keyOf(id, index) }))
		.sort((a, b) => a.key - b.key || a.index - b.index)
		.map(x => x.id)
}

/**
 * Order the nodes within each rank to reduce crossings (the barycenter heuristic, two sweeps: once following
 * the dependency direction, once against it). A node with no neighbour in the adjacent rank keeps its place.
 * Seeded by the input node order, so the result is deterministic.
 */
export function orderRanks(
	nodeIds: readonly string[],
	ranks: Map<string, number>,
	deps: Map<string, Set<string>>
): Map<number, string[]> {
	const byRank = groupByRank(nodeIds, ranks)
	const rankKeys = [...byRank.keys()].sort((a, b) => a - b)
	if (!rankKeys.length) return byRank
	// successors[id] = the nodes that depend on id (the reverse of deps), for the against-the-flow sweep.
	const successors = new Map<string, Set<string>>()
	for (const [id, ds] of deps) {
		for (const d of ds) {
			const set = successors.get(d) ?? new Set<string>()
			set.add(id)
			successors.set(d, set)
		}
	}
	const indexInRank = () => {
		const pos = new Map<string, number>()
		for (const r of rankKeys) (byRank.get(r) ?? []).forEach((id, i) => pos.set(id, i))
		return pos
	}
	const sweep = (keys: number[], neighbourRank: (r: number) => number, neighboursOf: (id: string) => Iterable<string>) => {
		const pos = indexInRank()
		for (const r of keys) {
			const nr = neighbourRank(r)
			const neighbourSet = new Set(byRank.get(nr) ?? [])
			const ids = byRank.get(r) ?? []
			const ordered = stableSortByKey(ids, (id, index) => {
				const ns = [...neighboursOf(id)].filter(n => neighbourSet.has(n))
				if (!ns.length) return index
				return ns.reduce((s, n) => s + (pos.get(n) ?? 0), 0) / ns.length
			})
			byRank.set(r, ordered)
			ordered.forEach((id, i) => pos.set(id, i))
		}
	}
	// Down the flow: order each rank by the mean position of its predecessors one rank up.
	sweep(
		rankKeys.slice(1),
		r => r - 1,
		id => deps.get(id) ?? []
	)
	// Up the flow: order each rank by the mean position of its successors one rank down.
	sweep(
		[...rankKeys].reverse().slice(1),
		r => r + 1,
		id => successors.get(id) ?? []
	)
	return byRank
}

/**
 * Place every real node (never a terminal) from its rank and in-rank order. Ranks are separated by the
 * largest card in the band plus the rank gap, so cards in neighbouring ranks can never overlap whatever their
 * sizes; within a band cards run along the cross axis, centred about 0.
 */
export function place(order: Map<number, string[]>, opts: PlaceOptions = {}): Record<string, { x: number; y: number }> {
	const direction = opts.direction ?? "TB"
	const sizes = opts.sizes
	const sizeOf = (id: string): Size => sizes?.get(id) ?? DEFAULT_NODE_SIZE
	const rankKeys = [...order.keys()].sort((a, b) => a - b)
	const out: Record<string, { x: number; y: number }> = {}
	if (direction === "LR") {
		const { col, row } = GAPS.LR
		let x = 0
		for (const r of rankKeys) {
			const ids = order.get(r) ?? []
			const bandW = ids.reduce((m, id) => Math.max(m, sizeOf(id).w), 0)
			const totalH = ids.reduce((s, id) => s + sizeOf(id).h, 0) + row * Math.max(0, ids.length - 1)
			let y = -totalH / 2
			for (const id of ids) {
				const sz = sizeOf(id)
				out[id] = { x, y }
				y += sz.h + row
			}
			x += bandW + col
		}
		return out
	}
	const { row, card } = GAPS.TB
	let y = 0
	for (const r of rankKeys) {
		const ids = order.get(r) ?? []
		const bandH = ids.reduce((m, id) => Math.max(m, sizeOf(id).h), 0)
		const totalW = ids.reduce((s, id) => s + sizeOf(id).w, 0) + card * Math.max(0, ids.length - 1)
		let x = -totalW / 2
		for (const id of ids) {
			const sz = sizeOf(id)
			out[id] = { x, y }
			x += sz.w + card
		}
		y += bandH + row
	}
	return out
}

/** Rank, order and place a graph in one call — the single entry the builder uses to auto-arrange. */
export function arrange(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], opts: PlaceOptions = {}): ArrangeResult {
	const { ranks, cyclic, maxRank } = rankNodes(nodes, edges)
	const deps = dependencies(nodes, edges)
	const order = orderRanks(
		nodes.map(n => n.id),
		ranks,
		deps
	)
	const positions = place(order, opts)
	return { positions, ranks, order, cyclic, maxRank }
}

/** Whether a set of placed positions has any two cards overlapping, at the default card box (for tests/guards). */
export function hasOverlap(positions: Record<string, { x: number; y: number }>, box: Size = CARD_BOX): boolean {
	return anyOverlap(Object.values(positions), box)
}
