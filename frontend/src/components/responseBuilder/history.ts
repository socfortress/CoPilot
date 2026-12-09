// Undo / redo for the Response Builder (D19). A pure, Vue-free snapshot-and-ring-buffer: the builder watches
// a structural key of its graph and records it here, and undo/redo hand back the key to re-apply. The snapshot
// carries only what an undo must restore — each block's type, rounded position, bindings, for-each, params,
// name (and whether it was hand-picked) and notes, plus the edges' {source, target, branch} and the flow
// direction. It deliberately EXCLUDES a node's live `result` and an edge's random id, so run-polling and an
// edge re-brand never record a history entry and an undo never wipes a block's results. Kept pure (plain
// arrays, an injected clock) so the snapshot/restore and the ring buffer are tested without mounting the builder.

/** The minimum a snapshot reads off a canvas block (a builder FlowNode satisfies it). */
export interface HistoryNodeInput {
	id: string
	position: { x: number; y: number }
	data: {
		def: { type: string }
		bindings: Record<string, unknown>
		foreach?: { node: string; path?: string } | null
		params?: Record<string, string>
		name?: string | null
		nameCustom?: boolean
		notes?: string
	}
}

/** The minimum a snapshot reads off a canvas edge. */
export interface HistoryEdgeInput {
	source: string
	target: string
	branch?: string | null
}

/** One block in a snapshot: everything an undo must put back, never the live run result. */
export interface SnapNode {
	id: string
	type: string
	position: { x: number; y: number }
	bindings: Record<string, unknown>
	foreach: { node: string; path?: string } | null
	params: Record<string, string>
	name: string | null
	nameCustom: boolean
	notes: string | null
}

/** One edge in a snapshot: its ends and branch only (never the canvas-only random id). */
export interface SnapEdge {
	source: string
	target: string
	branch: string | null
}

/** A whole-canvas structural snapshot. Its JSON.stringify is the ring buffer's key. */
export interface GraphSnapshot {
	nodes: SnapNode[]
	edges: SnapEdge[]
	direction: string
}

/** A node rebuilt from a snapshot: a builder FlowNode but for its live result, which the caller merges back. */
export interface RestoredNode {
	id: string
	type: "playbook"
	position: { x: number; y: number }
	data: {
		def: unknown
		bindings: Record<string, unknown>
		result: null
		params: Record<string, string>
		foreach: { node: string; path?: string } | null
		name?: string
		nameCustom: boolean
		notes?: string
	}
}

export interface RestoredGraph {
	nodes: RestoredNode[]
	edges: SnapEdge[]
}

/** A deep, order-preserving copy of a plain JSON value (bindings/params never share a reference with a snapshot). */
function cloneJson<T>(value: T): T {
	try {
		return JSON.parse(JSON.stringify(value)) as T
	} catch {
		return value
	}
}

/**
 * The structural snapshot of a canvas: positions rounded, the live `result` and the edges' ids dropped, so two
 * equal canvases serialize byte-for-byte and a result-only change or an edge re-brand never moves the key.
 */
export function cloneGraph(nodes: HistoryNodeInput[], edges: HistoryEdgeInput[], direction: string): GraphSnapshot {
	return {
		nodes: nodes.map(n => ({
			id: n.id,
			type: n.data.def.type,
			position: { x: Math.round(n.position.x), y: Math.round(n.position.y) },
			bindings: cloneJson(n.data.bindings ?? {}),
			foreach: n.data.foreach ? { node: n.data.foreach.node, path: n.data.foreach.path } : null,
			params: cloneJson(n.data.params ?? {}),
			name: n.data.name ?? null,
			nameCustom: !!n.data.nameCustom,
			notes: n.data.notes ?? null
		})),
		edges: edges.map(e => ({ source: e.source, target: e.target, branch: e.branch ?? null })),
		direction
	}
}

/**
 * Rebuild a snapshot's blocks and edges, re-resolving each block's `def` by type from `defByType` and dropping
 * a block whose type is no longer in the registry (exactly as loadPlaybook/openRun drop one). `result` is null:
 * the caller re-merges the live result by id, so an undo never discards a block's run output.
 */
export function restoreGraph(snap: GraphSnapshot, defByType: Record<string, unknown>): RestoredGraph {
	const nodes: RestoredNode[] = []
	for (const n of snap.nodes) {
		const def = Object.hasOwn(defByType, n.type) ? defByType[n.type] : undefined
		if (!def) continue
		nodes.push({
			id: n.id,
			type: "playbook",
			position: { x: n.position.x, y: n.position.y },
			data: {
				def,
				bindings: cloneJson(n.bindings ?? {}),
				result: null,
				params: cloneJson(n.params ?? {}),
				foreach: n.foreach ? { node: n.foreach.node, path: n.foreach.path } : null,
				name: n.name ?? undefined,
				nameCustom: !!n.nameCustom,
				notes: n.notes ?? undefined
			}
		})
	}
	const present = new Set(nodes.map(n => n.id))
	// Keep only edges whose ends both survived (a dropped block's edges go with it).
	const edges = snap.edges.filter(e => present.has(e.source) && present.has(e.target)).map(e => ({ source: e.source, target: e.target, branch: e.branch }))
	return { nodes, edges }
}

/** A snapshot's ring-buffer key: its deterministic JSON. */
export function snapshotKey(snap: GraphSnapshot): string {
	return JSON.stringify(snap)
}

export interface History {
	/**
	 * Record a key at time `now`; a no-op when it equals the current top. A record within `coalesceMs` of the
	 * previous one replaces it (a typing / drag burst is one step), unless either is `discrete` (an add, a
	 * delete, a paste: always its own step) or an undo / redo came in between (the state it returned to is
	 * never overwritten). Any record after an undo drops the redo tail first.
	 */
	record: (key: string, now: number, discrete?: boolean) => void
	/** The key to re-apply after an undo, or null at the oldest state. */
	undo: () => string | null
	/** The key to re-apply after a redo, or null at the newest state. */
	redo: () => string | null
	/** Re-seed the buffer to one state (a load / clear): the next record always starts a fresh step. */
	reset: (key: string) => void
	/**
	 * Swap the current state in place (a layout correction that is not an edit): no new step, the redo tail and
	 * the depth kept, and the next record starts a step of its own.
	 */
	replaceCurrent: (key: string) => void
	canUndo: () => boolean
	canRedo: () => boolean
	/** The current key, or null when empty. */
	current: () => string | null
}

/** A bounded undo/redo ring buffer: `limit` snapshots deep (oldest dropped), bursts within `coalesceMs` merged. */
export function createHistory(opts?: { limit?: number; coalesceMs?: number }): History {
	const limit = Math.max(1, opts?.limit ?? 100)
	const coalesceMs = opts?.coalesceMs ?? 500
	const keys: string[] = []
	let idx = -1
	// -Infinity so the first record after construction or a reset is never coalesced into the seed.
	let lastAt = Number.NEGATIVE_INFINITY

	function record(key: string, now: number, discrete = false): void {
		if (idx >= 0 && keys[idx] === key) return
		// A new edit after an undo discards the redo tail, by truncating the array length (not by array slicing),
		// and never coalesces into the state the undo returned to.
		if (idx < keys.length - 1) {
			keys.length = idx + 1
			lastAt = Number.NEGATIVE_INFINITY
		}
		// Within the coalesce window, replace the top so a typing / drag burst stays one undo step.
		if (!discrete && idx >= 0 && now - lastAt < coalesceMs) {
			keys[idx] = key
			lastAt = now
			return
		}
		keys.push(key)
		idx = keys.length - 1
		// A discrete step is never the start of a burst: the next record is a step of its own.
		lastAt = discrete ? Number.NEGATIVE_INFINITY : now
		// Cap the depth, dropping the oldest with shift() (not by array slicing).
		while (keys.length > limit) {
			keys.shift()
			idx--
		}
	}

	function undo(): string | null {
		if (idx <= 0) return null
		idx--
		lastAt = Number.NEGATIVE_INFINITY
		return keys[idx]
	}

	function redo(): string | null {
		if (idx >= keys.length - 1) return null
		idx++
		lastAt = Number.NEGATIVE_INFINITY
		return keys[idx]
	}

	function reset(key: string): void {
		keys.length = 0
		keys.push(key)
		idx = 0
		lastAt = Number.NEGATIVE_INFINITY
	}

	function replaceCurrent(key: string): void {
		if (idx < 0) return
		keys[idx] = key
		lastAt = Number.NEGATIVE_INFINITY
	}

	return {
		record,
		undo,
		redo,
		reset,
		replaceCurrent,
		canUndo: () => idx > 0,
		canRedo: () => idx < keys.length - 1,
		current: () => (idx >= 0 ? keys[idx] : null)
	}
}
