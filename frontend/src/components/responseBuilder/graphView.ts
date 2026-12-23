// The canvas's Start / End anchors and the dashed data-dependency edges (D10), as pure functions (no Vue,
// no I/O). The builder keeps its real `nodes`/`edges` terminal-free; this layer overlays `__start__` and
// `__end__` and the derived edges for the canvas only, and `stripVirtual` takes them back out of every
// payload (launch, dry run, save, export) so the backend never sees a terminal node or a derived edge.
// DE-6: the Start → roots and leaves → End spine (spineEdges) is part of that overlay too: dashed, neutral,
// never selectable, and stripped like every other edge that touches a terminal.
import type { RunRowLike, Tone } from "./blockView"
import {
	CARD_BOX,
	DRY_RUN_OK_VIEW,
	DRY_RUN_REFUSED_VIEW,
	dryRunExtras,
	dryRunHasRefusals,
	dryRunTally,
	ENGINE_FAILED_SUMMARY,
	runStatusView,
	stoppedForModeChange
} from "./blockView"
import { onlyWaitsForShuffleInput, WAITING_RUN_OUTCOME } from "./shuffleWaiting"

/** The virtual Start / End node ids (never saved, never sent). */
export const START_ID = "__start__"
export const END_ID = "__end__"
/** A derived (data-dependency) edge's id prefix. */
export const DERIVED_PREFIX = "derived:"
/** DE-6: a spine edge's id prefix (Start → a root block, a leaf block → End). */
export const SPINE_PREFIX = "spine:"
/**
 * How far a line runs straight out of a port before it turns: 20px, or half the gap to the next card when the two are
 * closer than that (the overlap resolver leaves 24px), since past the middle the two straight ends would cross in a loop.
 * A line that goes back up the flow, or leaves from a card's side (a failure path), keeps the 20px.
 */
export function portOffset(e: { sourceX: number; sourceY: number; targetX: number; targetY: number; sourcePosition?: string; targetPosition?: string }): number {
	const down = (e.sourcePosition ?? "bottom") === "bottom" && (e.targetPosition ?? "top") === "top"
	const across = e.sourcePosition === "right" && e.targetPosition === "left"
	const gap = down ? e.targetY - e.sourceY : across ? e.targetX - e.sourceX : 0
	return gap > 0 ? Math.min(20, gap / 2) : 20
}

/** The gap the terminals keep above the top-most block and below the bottom-most. */
export const TERMINAL_GAP = 48

/**
 * The canvas flow direction (D12): top-to-bottom or left-to-right. Owned here (not in layout.ts) so layout.ts
 * can import it without a cycle — graphView imports nothing from layout.
 */
export type LayoutDirection = "TB" | "LR"

export function isTerminalId(id: unknown): boolean {
	return id === START_ID || id === END_ID
}

interface EdgeLike {
	id?: unknown
	source?: unknown
	target?: unknown
}

/** A derived edge, a spine edge, or any edge that touches a terminal — the edges `stripVirtual` removes. */
export function isVirtualEdge(e: EdgeLike): boolean {
	if (typeof e.id === "string" && (e.id.startsWith(DERIVED_PREFIX) || e.id.startsWith(SPINE_PREFIX))) return true
	return isTerminalId(e.source) || isTerminalId(e.target)
}

interface DerivedNodeLike {
	id: string
	data?: {
		bindings?: Record<string, unknown> | null
		foreach?: { node?: string | null } | null
	} | null
}

export interface DerivedEdge {
	id: string
	source: string
	target: string
	selectable: false
	deletable: false
	focusable: false
	data: { derived: true }
	style: Record<string, string | number>
}

const DERIVED_STYLE: Record<string, string | number> = { stroke: "var(--rb-fg-3)", strokeWidth: 1, strokeDasharray: "4 4" }

function derivedEdge(source: string, target: string): DerivedEdge {
	return {
		id: `${DERIVED_PREFIX}${source}->${target}`,
		source,
		target,
		selectable: false,
		deletable: false,
		focusable: false,
		data: { derived: true },
		style: DERIVED_STYLE
	}
}

/** The upstream node ids a node's inputs and for-each depend on (the same set the executor treats as a dependency). */
export function dependencyIds(node: DerivedNodeLike): string[] {
	const out: string[] = []
	const bindings = node.data?.bindings
	if (bindings && typeof bindings === "object") {
		for (const value of Object.values(bindings)) {
			if (value && typeof value === "object" && "node" in value) {
				const id = (value as { node?: unknown }).node
				if (typeof id === "string" && id) out.push(id)
			}
		}
	}
	const fe = node.data?.foreach
	if (fe && typeof fe.node === "string" && fe.node) out.push(fe.node)
	return out
}

/**
 * The dashed data-dependency edges between real nodes: one per (source → target) pair a node's bindings or
 * for-each read from, deduped, self-references and pairs already joined by a solid user edge dropped, and
 * never touching a terminal id.
 */
export function derivedEdges(nodes: readonly DerivedNodeLike[], edges: readonly EdgeLike[]): DerivedEdge[] {
	if (!nodes.length) return []
	// A derived edge is only drawn when its source is a real node still in the graph — the same filter the
	// executor applies (`binding.node in by_id`). A binding left dangling by a deleted block would otherwise
	// make Vue Flow log "node not found" and skip the edge on every render.
	const ids = new Set(nodes.map(n => n.id))
	const solid = new Set<string>()
	for (const e of edges) {
		if (typeof e.source === "string" && typeof e.target === "string") solid.add(`${e.source}->${e.target}`)
	}
	const seen = new Set<string>()
	const out: DerivedEdge[] = []
	for (const node of nodes) {
		for (const src of dependencyIds(node)) {
			const tgt = node.id
			if (src === tgt || isTerminalId(src) || isTerminalId(tgt) || !ids.has(src)) continue
			const key = `${src}->${tgt}`
			if (seen.has(key) || solid.has(key)) continue
			seen.add(key)
			out.push(derivedEdge(src, tgt))
		}
	}
	return out
}

/**
 * DE-6: a spine edge, Start → a root block or a leaf block → End. An edge type of its own (SpineEdge, never
 * PlaybookEdge, so it has no delete or insert control), not selectable, deletable, focusable or updatable.
 */
export interface SpineEdge {
	id: string
	source: string
	target: string
	type: "spine"
	selectable: false
	deletable: false
	focusable: false
	updatable: false
	data: { spine: true }
}

/** How a run went through a spine edge: through it, not through it, or not there yet. */
export type SpineRunState = "taken" | "not-taken" | "idle"

const NOT_YET: ReadonlySet<string> = new Set(["pending", "running", "awaiting_approval", "awaiting_prompt", "interrupted"])

/**
 * A spine edge's state from the status of the block it joins. From Start: taken once the block began, not taken when it
 * was skipped. To End: taken once the block succeeded, not taken when it ended any other way. `idle` before that.
 */
export function spineRunState(end: "start" | "end", status: string | null | undefined): SpineRunState {
	if (!status || status === "pending") return "idle"
	if (end === "start") return status === "skipped" || status === "cancelled" ? "not-taken" : "taken"
	if (NOT_YET.has(status)) return "idle"
	return status === "ok" || status === "empty" ? "taken" : "not-taken"
}

function spineEdge(source: string, target: string): SpineEdge {
	return {
		id: `${SPINE_PREFIX}${source}->${target}`,
		source,
		target,
		type: "spine",
		selectable: false,
		deletable: false,
		focusable: false,
		updatable: false,
		data: { spine: true }
	}
}

/**
 * The blocks the spine joins (SOAR_BUILDER_DESIGN.md §3.3): the roots, with no incoming flow edge and no data
 * dependency, and the leaves, with no outgoing flow edge and no dependants. Links count the real edges between
 * known blocks (self-loops, terminals and unknown ids ignored) and every block's data dependencies
 * (`dependencyIds`, whatever the data-links toggle shows).
 *
 * A cycle nothing enters has no root of its own: after walking forward from the roots, any block still unreached
 * sits downstream of such a cycle. Stepping back through its predecessors (all unreached too) reaches a block
 * twice, which is on the cycle: it becomes a root and the walk goes on from it. The leaves are found the same way
 * with the directions swapped. So every block is reached from Start and reaches End, the search always ends, and
 * the order follows `nodes`.
 */
export function spineEnds(nodes: readonly DerivedNodeLike[], edges: readonly EdgeLike[]): { roots: string[]; leaves: string[] } {
	const ids: string[] = []
	const known = new Set<string>()
	for (const n of nodes) {
		if (typeof n.id !== "string" || isTerminalId(n.id) || known.has(n.id)) continue
		known.add(n.id)
		ids.push(n.id)
	}
	const prev = new Map<string, Set<string>>()
	const next = new Map<string, Set<string>>()
	for (const id of ids) {
		prev.set(id, new Set())
		next.set(id, new Set())
	}
	const link = (s: unknown, t: unknown) => {
		if (typeof s !== "string" || typeof t !== "string" || s === t || !known.has(s) || !known.has(t)) return
		next.get(s)?.add(t)
		prev.get(t)?.add(s)
	}
	for (const e of edges) link(e.source, e.target)
	for (const n of nodes) {
		for (const dep of dependencyIds(n)) link(dep, n.id)
	}
	const side = (into: Map<string, Set<string>>, out: Map<string, Set<string>>): string[] => {
		const chosen: string[] = []
		const seen = new Set<string>()
		const walk = (from: string) => {
			const stack = [from]
			while (stack.length) {
				const at = stack.pop() as string
				if (seen.has(at)) continue
				seen.add(at)
				for (const t of out.get(at) || []) {
					if (!seen.has(t)) stack.push(t)
				}
			}
		}
		for (const id of ids) {
			if ((into.get(id)?.size ?? 0) === 0) {
				chosen.push(id)
				walk(id)
			}
		}
		for (const id of ids) {
			if (seen.has(id)) continue
			// every predecessor of an unreached block is unreached too (else the walk would have reached it)
			let at = id
			const path = new Set<string>()
			while (!path.has(at)) {
				path.add(at)
				const first = into.get(at)?.values().next()
				if (!first || first.done) break
				at = first.value
			}
			chosen.push(at)
			walk(at)
		}
		return chosen
	}
	return { roots: side(prev, next), leaves: side(next, prev) }
}

/**
 * DE-6: the Start → roots and leaves → End spine the canvas draws (none on an empty graph). Canvas only: the
 * builder puts these first in `flowEdges` (so they are drawn under the real edges), its setter and `stripVirtual`
 * drop them. They are no part of the run's own edge states: `spineRunState` says how a run went through one.
 */
export function spineEdges(nodes: readonly DerivedNodeLike[], edges: readonly EdgeLike[]): SpineEdge[] {
	if (!nodes.length) return []
	const { roots, leaves } = spineEnds(nodes, edges)
	return [...roots.map(id => spineEdge(START_ID, id)), ...leaves.map(id => spineEdge(id, END_ID))]
}

/** The dashed Start → End placeholder shown on an empty canvas. */
export function emptyFlowEdge(): DerivedEdge {
	return derivedEdge(START_ID, END_ID)
}

/** Which pane the Build (left) side shows for the current selection: a terminal's pane, a block's config, or Add. */
export type LeftView = "start" | "end" | "configure" | "add"
export function leftViewFor(selectedId: string | null, hasSelectedNode: boolean): LeftView {
	if (selectedId === START_ID) return "start"
	if (selectedId === END_ID) return "end"
	return hasSelectedNode ? "configure" : "add"
}

/** Whether Delete / Backspace removes the current selection — never a Start / End anchor, and never nothing. */
export function deletableSelection(selectedId: string | null): boolean {
	return !!selectedId && !isTerminalId(selectedId)
}

interface GraphLike<N extends { id: string }, E extends EdgeLike> {
	nodes: N[]
	edges: E[]
}

/** A graph with every terminal node and virtual edge removed — applied to every payload the backend sees. */
export function stripVirtual<N extends { id: string }, E extends EdgeLike>(graph: GraphLike<N, E>): GraphLike<N, E> {
	return {
		nodes: graph.nodes.filter(n => !isTerminalId(n.id)),
		edges: graph.edges.filter(e => !isVirtualEdge(e))
	}
}

interface Positioned {
	id?: string
	position: { x: number; y: number }
}
interface Point {
	x: number
	y: number
}

/** DE-2: the painted sizes placeTerminals may use: each block's (by id) and the two terminals' own. */
export interface MeasuredTerminalSizes {
	sizeOf: (id: string) => { w: number; h: number } | undefined
	start?: { w: number; h: number }
	end?: { w: number; h: number }
}

/**
 * Where Start and End sit relative to the blocks; fixed defaults when empty. Top-to-bottom (the default): Start
 * above the top-most block, End below the bottom-most. Left-to-right: Start left of the left-most block, End
 * right of the right-most. The `box` and `direction` arguments default so the existing one-argument callers
 * (and graphView.spec) keep the top-to-bottom placement unchanged.
 *
 * With `measured` (DE-2), the blocks' extent is read from each block's painted size (else `box`) and each
 * terminal is placed by its own size (else `box`): Start ends TERMINAL_GAP before the blocks begin (anchored by
 * its bottom edge in TB, its right edge in LR, so a Start that grows with run inputs grows away from the blocks)
 * and End begins TERMINAL_GAP after they end, both centred on the extent's cross axis. TERMINAL_GAP (48) is
 * more than the 24px card margin, so a terminal sits wholly outside the blocks' bounding box along the flow and
 * never overlaps a block. Without `measured` the output is exactly what it always was.
 */
export function placeTerminals(
	nodes: readonly Positioned[],
	box: { w: number; h: number } = CARD_BOX,
	direction: LayoutDirection = "TB",
	measured?: MeasuredTerminalSizes
): { start: Point; end: Point } {
	if (!nodes.length) return { start: { x: 80, y: 0 }, end: { x: 80, y: 180 } }
	if (measured) return placeMeasured(nodes, box, direction, measured)
	let minX = Number.POSITIVE_INFINITY
	let minY = Number.POSITIVE_INFINITY
	let maxX = Number.NEGATIVE_INFINITY
	let maxY = Number.NEGATIVE_INFINITY
	for (const n of nodes) {
		minX = Math.min(minX, n.position.x)
		minY = Math.min(minY, n.position.y)
		maxX = Math.max(maxX, n.position.x)
		maxY = Math.max(maxY, n.position.y)
	}
	// Auto-arrange centres each rank about x=0 (TB) / y=0 (LR), so the terminals sit over the blocks' cross-axis
	// centre — not the left-/top-most card — for a multi-root graph. One root collapses minX==maxX, unchanged.
	if (direction === "LR") {
		const cy = (minY + maxY) / 2
		return { start: { x: minX - box.w - TERMINAL_GAP, y: cy }, end: { x: maxX + box.w + TERMINAL_GAP, y: cy } }
	}
	const cx = (minX + maxX) / 2
	return { start: { x: cx, y: minY - TERMINAL_GAP }, end: { x: cx, y: maxY + box.h + TERMINAL_GAP } }
}

function placeMeasured(
	nodes: readonly Positioned[],
	box: { w: number; h: number },
	direction: LayoutDirection,
	measured: MeasuredTerminalSizes
): { start: Point; end: Point } {
	let minX = Number.POSITIVE_INFINITY
	let minY = Number.POSITIVE_INFINITY
	let maxRight = Number.NEGATIVE_INFINITY
	let maxBottom = Number.NEGATIVE_INFINITY
	for (const n of nodes) {
		const size = (n.id !== undefined ? measured.sizeOf(n.id) : undefined) ?? box
		minX = Math.min(minX, n.position.x)
		minY = Math.min(minY, n.position.y)
		maxRight = Math.max(maxRight, n.position.x + size.w)
		maxBottom = Math.max(maxBottom, n.position.y + size.h)
	}
	const s = measured.start ?? box
	const e = measured.end ?? box
	if (direction === "LR") {
		const cy = (minY + maxBottom) / 2
		return { start: { x: minX - TERMINAL_GAP - s.w, y: cy - s.h / 2 }, end: { x: maxRight + TERMINAL_GAP, y: cy - e.h / 2 } }
	}
	const cx = (minX + maxRight) / 2
	return { start: { x: cx - s.w / 2, y: minY - TERMINAL_GAP - s.h }, end: { x: cx - e.w / 2, y: maxBottom + TERMINAL_GAP } }
}

/**
 * The edges the canvas draws: the user's solid edges, plus (while data links are shown) the dashed derived
 * dependency edges, or — on an empty canvas — the Start → End placeholder. The single definition of the
 * data-links gate (D12), shared by the builder's `flowEdges` and asserted directly by graphView.spec.
 */
export function flowEdgesFor<E extends EdgeLike>(
	edges: readonly E[],
	nodes: readonly DerivedNodeLike[],
	dataLinksVisible: boolean
): (E | DerivedEdge)[] {
	if (!nodes.length) return [...edges, emptyFlowEdge()]
	return [...edges, ...(dataLinksVisible ? derivedEdges(nodes, edges) : [])]
}

export interface StartInputRow {
	key: string
	label: string
	value: string
}

/** The run inputs that are set, as one row each, plus how many are still unset — for the Start block's subtitle. */
export function startInputRows(
	entities: Record<string, string>,
	entityTypes: readonly { key: string; label: string }[]
): { rows: StartInputRow[]; unsetCount: number } {
	const rows: StartInputRow[] = []
	let unsetCount = 0
	for (const ent of entityTypes) {
		const raw = entities[ent.key]
		const value = typeof raw === "string" ? raw.trim() : ""
		if (value) rows.push({ key: ent.key, label: ent.label, value })
		else unsetCount++
	}
	return { rows, unsetCount }
}

export type OutcomeTone = "success" | "error" | "warning" | "info" | "muted"
export interface RunOutcome {
	icon: string
	tone: OutcomeTone
	text: string
}

/**
 * The End block's subtitle after a run: the outcome sentence, its tone and icon. DE-3: a finished dry run executed
 * nothing, so it never reads as a green success: "Dry run finished — N of M blocks would run" in the info tone, with
 * its refused and skipped blocks said plainly (counted from `nodes`, the run's block rows, when given).
 */
export function runOutcomeText(
	status: string,
	dryRun: boolean,
	okCount: number,
	nodeCount: number,
	nodes?: readonly RunRowLike[] | null
): RunOutcome {
	const kind = dryRun ? "Dry run" : "Run"
	if (dryRun && status === "completed") {
		const t = dryRunTally(nodes, okCount)
		const head = `Dry run finished — ${t.wouldRun} of ${nodeCount} ${nodeCount === 1 ? "block" : "blocks"} would run`
		const text = [head, ...dryRunExtras(t)].join(" · ")
		// a block the real run would refuse is the dry run's most important finding: said in the warning tone
		if (dryRunHasRefusals(t)) return { icon: DRY_RUN_REFUSED_VIEW.icon, tone: "warning", text }
		return { icon: DRY_RUN_OK_VIEW.icon, tone: "info", text }
	}
	// DE-9: every status's icon and tone come from the run-status vocabulary (runStatusView, given the block rows), so
	// the End card, the Build pane, Recent runs and the run-end toast agree; only the sentence is the card's own
	const v = runStatusView(status, { dryRun, okCount, nodeCount, nodes })
	const look: { icon: string; tone: OutcomeTone } = { icon: v.icon, tone: v.tone === "primary" ? "info" : v.tone }
	// RB-6: a live run whose waiting blocks a resume skipped for a changed endpoint mode stopped (warning tone, from runStatusView)
	if (status === "completed" && !dryRun && stoppedForModeChange(nodes)) {
		return { ...look, text: `${kind} stopped: endpoint mode changed — ${okCount} of ${nodeCount} succeeded` }
	}
	if (status === "completed") return { ...look, text: `${kind} completed — ${okCount} of ${nodeCount} succeeded` }
	// RB-5: a run only fails when the engine hit an internal error: the End card says so, with the server's fixed reason
	if (status === "failed") return { ...look, text: `${kind} failed. ${ENGINE_FAILED_SUMMARY}` }
	// a run waiting only for answers to prompts says so ("Waiting for answer"), as the Build pane does
	if (status === "awaiting_approval") return { ...look, text: v.word }
	if (status === "running") return { ...look, text: `${kind} running` }
	// SB-15: a run whose interrupted blocks all wait for a User Input answer in Shuffle is waiting, not "interrupted"
	if (status === "interrupted" && !dryRun && onlyWaitsForShuffleInput(nodes)) return { ...look, text: `${kind} ${WAITING_RUN_OUTCOME}` }
	return { ...look, text: `${kind} ${status.replace(/_/g, " ")}` }
}

/** The Start block's view: its alert, customer and the run inputs that are set. */
export interface StartView {
	kind: "start"
	alertId: number | null
	alertName: string
	customer: string
	rows: StartInputRow[]
	unsetCount: number
}

/** The End block's view: the writes/changes before a run, progress while it runs, the outcome after. */
export interface EndView {
	kind: "end"
	phase: "pre" | "running" | "outcome"
	/** The blast-radius chips (workspace.ts blastChips), each in its tone: a close is red, egress amber. */
	chips: { key: string; icon: string; text: string; tone: Tone }[]
	progress: { done: number; total: number } | null
	outcome: RunOutcome | null
}

export type TerminalView = StartView | EndView

/**
 * PB-11: what a delete key removes from the canvas. Vue Flow's own delete key is off (ResponseBuilder.vue
 * `:delete-key-code="null"`), so the builder's handler is the only delete path: Delete and Backspace remove the selected
 * blocks (through removeNodes, which clears the bindings that read them), and only Backspace removes selected
 * connections (CANVAS_EDGE_KEYS: "Delete never removes a connection"). Any other key removes nothing. Pure.
 */
export function deleteKeyTargets(key: string, blockIds: readonly string[], edgeIds: readonly string[]): { blocks: string[]; edges: string[] } {
	if (key === "Delete") return { blocks: [...blockIds], edges: [] }
	if (key === "Backspace") return { blocks: [...blockIds], edges: [...edgeIds] }
	return { blocks: [], edges: [] }
}
