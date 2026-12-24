// Edge routing for the Response Builder's SOAR-style connections (D11), as pure functions (no Vue, no I/O).
// Every edge-creation path — the "+" under a block, a connect-drag onto empty canvas, a midpoint insert, a
// drag from a Decision handle, and the kept Branches dropdown — funnels through these helpers, so a graph
// built with "+"/drags serialises byte-identically to one built with the dropdown (acceptance 6). The one
// source of truth is `edge.branch` ("true"/"false"/"failure"/undefined), top-level on the edge and unchanged from
// D04. CF-7 adds "failure": an "on failure" edge, taken only when its source ended in an error.
import type { PlaybookBranch } from "@/types/playbooks.d"
import { DERIVED_PREFIX, END_ID, START_ID } from "./graphView"
import { visibleText } from "./untrustedText"

/** The edge shape these helpers read: only its source/target and the branch it carries. */
export interface RoutedEdge {
	source: string
	target: string
	branch?: string
	sourceHandle?: string
}

/** CF-7: the branch label of an "on failure" edge (backend schema FAILURE_BRANCH), and its source handle's id. */
export const FAILURE_BRANCH = "failure" as const

/**
 * The only branch values that mean anything: "true", "false", "failure" (CF-7), or undefined (a plain / "always"
 * edge). Anything else (an unknown value, null, another letter case) normalises to undefined, so a stray value never
 * becomes a handle id. "failure" is kept, so a saved, loaded, pasted or undone failure edge stays one.
 */
export function normalizeBranch(branch: string | null | undefined): PlaybookBranch | undefined {
	return branch === "true" || branch === "false" || branch === FAILURE_BRANCH ? branch : undefined
}

/**
 * What the backend sees for an edge: its two ends and the branch ("true"/"false"/"failure"/null), nothing else.
 * `brandEdge` adds canvas-only fields (`type`, `sourceHandle`, `markerEnd`, `data`) for Vue Flow; this is the
 * single projection the launch and save payloads use, so those fields can never reach the backend (the
 * security guarantee behind D11's edge branding) and any other branch is dropped to null.
 */
export function edgePayload(edge: RoutedEdge): { source: string; target: string; branch: PlaybookBranch | null } {
	return { source: edge.source, target: edge.target, branch: normalizeBranch(edge.branch) ?? null }
}

/**
 * The branch a new edge leaving `source` carries. A `true`/`false` source handle (a drag from a Decision's
 * named handle) wins. Otherwise, for a Decision, the next unused branch — `true`, then `false`, then
 * undefined once both are taken (the if/else default the "+" uses). A non-decision source is always plain.
 * CF-7: the "failure" handle (or a menu opened from it) makes a failure edge, only when the source can fail
 * (`canFail`); from a Join, a Prompt or a Sub-playbook block it is a plain edge (undefined), never a failure edge
 * the backend would refuse.
 */
export function branchFor(
	source: string,
	sourceHandle: string | null | undefined,
	edges: readonly RoutedEdge[],
	isDecision: boolean,
	canFail = false
): PlaybookBranch | undefined {
	if (sourceHandle === FAILURE_BRANCH) return canFail ? FAILURE_BRANCH : undefined
	// Only a Decision has true/false handles, so a non-decision source is always a plain edge.
	if (!isDecision) return undefined
	if (sourceHandle === "true" || sourceHandle === "false") return sourceHandle
	const used = edges.filter(e => e.source === source).map(e => e.branch)
	if (!used.includes("true")) return "true"
	if (!used.includes("false")) return "false"
	return undefined
}

/** Whether `target` can reach `source` by walking the existing real edges forward (the cycle check). */
function reachesForward(target: string, source: string, edges: readonly RoutedEdge[]): boolean {
	// #1473: the edges by source once, so the walk is linear. Vue Flow asks this of every edge as a playbook loads,
	// and scanning every edge at every step made loading a 79-block playbook cost a quarter of a second here.
	const next = new Map<string, string[]>()
	for (const e of edges) {
		const out = next.get(e.source)
		if (out) out.push(e.target)
		else next.set(e.source, [e.target])
	}
	const seen = new Set<string>()
	const stack = [target]
	while (stack.length) {
		const cur = stack.pop() as string
		if (cur === source) return true
		if (seen.has(cur)) continue
		seen.add(cur)
		for (const t of next.get(cur) ?? []) stack.push(t)
	}
	return false
}

/** PB-11: the server's own text for a block caught in a circular chain of block references (validate.py `data_cycle`). */
export const DATA_CYCLE_TEXT = "This block is part of a circular chain of block references."

/**
 * PB-11: what a refused drawn edge says when it would close such a chain. Nothing is cyclic yet when the edge is drawn,
 * so it is worded as the consequence, with the server's term, and names the cause no edge shows: a binding (or a loop).
 */
export const DATA_CYCLE_DRAW_TEXT =
	"That would make a circular chain of block references: the block you're connecting from already uses the other block's output (or runs once per item of its list)."

/**
 * Why a connection from `source` to `target` is refused, as a fixed message, or null when it is allowed.
 * Refused: a self-loop, an edge into Start, an edge out of End, or one that would loop the flow back on
 * itself (the target can already reach the source over the existing edges). PB-11: `dataReaches(from, to)`, when given,
 * says whether `to` already depends on `from` through every dependency the engine counts (edges, a block's output read
 * by a binding, a for-each list: datapaths.ts `descendantsOf`); a connection closing such a chain is refused with
 * `DATA_CYCLE_DRAW_TEXT` (the server's term, worded as a consequence). Passed in, so this module never imports datapaths (which imports failurePaths, which
 * imports this one).
 */
export function connectionRefusal(
	source: string,
	target: string,
	edges: readonly RoutedEdge[],
	dataReaches?: (from: string, to: string) => boolean
): string | null {
	if (source === target) return "A block can't connect to itself."
	if (target === START_ID) return "Nothing connects into Start."
	if (source === END_ID) return "Nothing runs after End."
	if (reachesForward(target, source, edges)) return "That would loop the response back on itself."
	if (dataReaches?.(target, source)) return DATA_CYCLE_DRAW_TEXT
	return null
}

/** Whether a connection from `source` to `target` is allowed (the inverse of `connectionRefusal`). */
export function isValidConnection(
	source: string,
	target: string,
	edges: readonly RoutedEdge[],
	dataReaches?: (from: string, to: string) => boolean
): boolean {
	return !connectionRefusal(source, target, edges, dataReaches)
}

/** One end of a rewired edge: the half toward the new block keeps the old edge's branch and source handle. */
export interface RewiredEnd {
	source: string
	target: string
	branch?: string
	sourceHandle?: string
}

/**
 * Rewire an edge A→B through a new block inserted on it: A→new (inheriting A→B's branch and source handle,
 * so a branch edge stays on its Decision handle) and new→B (a plain flow edge).
 */
export function rewireThroughNode(oldEdge: RoutedEdge, newId: string): [RewiredEnd, RewiredEnd] {
	return [
		{ source: oldEdge.source, target: newId, branch: oldEdge.branch, sourceHandle: oldEdge.sourceHandle },
		{ source: newId, target: oldEdge.target }
	]
}

// --- RB-40: what a screen reader hears for a connection on the canvas ---------------------------------------------

/** A branch as it is said in a connection's name. */
const SPOKEN_BRANCH: Readonly<Record<PlaybookBranch, string>> = { true: "True branch", false: "False branch", failure: "On failure" }

/** One end of a connection as it is said: Start, End, else the block's visible name (never its id). */
export function edgeEndName(id: string, labels: Readonly<Record<string, string>>): string {
	if (id === START_ID) return "Start"
	if (id === END_ID) return "End"
	const own = Object.hasOwn(labels, id) ? labels[id] : ""
	return visibleText(own).trim() || "an unnamed block"
}

/**
 * A connection's accessible name, from the blocks' visible names: "Connection from Isolate host to Notify SOC", plus
 * ", True branch" / ", False branch" / ", On failure" for a branch, and "Data link from X to Y" for a derived data edge.
 * Replaces Vue Flow's "Edge from <id> to <id>".
 */
export function edgeAriaLabel(
	e: { id?: unknown; source: string; target: string; branch?: string | null; data?: Record<string, unknown> | null },
	labels: Readonly<Record<string, string>>
): string {
	const from = edgeEndName(e.source, labels)
	const to = edgeEndName(e.target, labels)
	if (typeof e.id === "string" && e.id.startsWith(DERIVED_PREFIX)) return `Data link from ${from} to ${to}`
	const dataBranch = e.data?.branch
	const br = normalizeBranch(e.branch ?? (typeof dataBranch === "string" ? dataBranch : undefined))
	return `Connection from ${from} to ${to}${br ? `, ${SPOKEN_BRANCH[br]}` : ""}`
}

/** The accessibility fields Vue Flow reads off a node or edge: its name, and what describes it (spread after its own). */
export interface A11yAttrs {
	ariaLabel?: string
	domAttributes?: { "aria-describedby"?: string }
}

/**
 * The node or edge with this name and description. The same object when it already carries both, so a model Vue Flow
 * wrote back is handed to it again unchanged; another `domAttributes` entry is kept; no description when null.
 */
export function withA11y<T extends A11yAttrs>(o: T, label: string, describedBy: string | null): T {
	const described = describedBy === null || o.domAttributes?.["aria-describedby"] === describedBy
	if (o.ariaLabel === label && described) return o
	return {
		...o,
		ariaLabel: label,
		...(describedBy ? { domAttributes: { ...o.domAttributes, "aria-describedby": describedBy } } : {})
	}
}
