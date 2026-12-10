// RB-15: a saved playbook can hold blocks whose type this CoPilot no longer offers. The builder can't rebuild them, so
// it leaves them off the canvas; these pure helpers say which, drop the edges that would point at them, and word the
// warning and the Save confirmation. Every id, name and type is the stored playbook's (untrusted): shown as text, never
// cut, through visibleText.
import { visibleText } from "./untrustedText"

/** A block the load could not rebuild: its id, its stored name (or null) and its type, all as stored. */
export interface DroppedBlock {
	id: string
	name: string | null
	type: string
}

interface LoadableNode {
	id: string
	type: string
	name?: string | null
}

/** A kept block that read a dropped one: the inputs cleared (they named it) and whether its for-each list went too. */
export interface DetachedBlock {
	id: string
	name: string | null
	inputs: string[]
	foreach: boolean
}

interface LoadableEdge {
	source: string
	target: string
}

/**
 * The blocks a load must leave out (`known(type)` false) and the edges it keeps: only those whose two ends are both
 * blocks it rebuilds, so no edge dangles (one naming an id the graph never had goes too). Kept edges are unchanged.
 */
export function splitLoadable<E extends LoadableEdge>(
	graph: { nodes?: LoadableNode[] | null; edges?: E[] | null },
	known: (type: string) => boolean
): { dropped: DroppedBlock[]; edges: E[] } {
	const kept = new Set<string>()
	const dropped: DroppedBlock[] = []
	for (const n of graph.nodes || []) {
		if (known(n.type)) kept.add(n.id)
		else dropped.push({ id: n.id, name: typeof n.name === "string" && n.name ? n.name : null, type: n.type })
	}
	const edges = (graph.edges || []).filter(e => kept.has(e.source) && kept.has(e.target))
	return { dropped, edges }
}

/**
 * A kept block's inputs and for-each without anything that names a dropped block, so the graph a Save sends never binds
 * to a block it doesn't hold (the server refuses that: noderef_unknown_target, foreach_source_missing). A block output
 * (`{node}`) naming a dropped block is cleared; a for-each list over one is cleared, and with it every for-each item
 * (`{item}`), which reads that list (itemref_without_foreach). `detached` says what went (null when nothing did).
 */
export function detachFromDropped<B>(
	node: { id: string; name?: string | null; inputs?: Record<string, B> | null; foreach?: { node: string } | null },
	dropped: ReadonlySet<string>
): { inputs: Record<string, B>; foreachDropped: boolean; detached: DetachedBlock | null } {
	const foreachDropped = !!node.foreach && dropped.has(node.foreach.node)
	const inputs: Record<string, B> = {}
	const cleared: string[] = []
	for (const [name, b] of Object.entries(node.inputs || {})) {
		const ref = b !== null && typeof b === "object" ? (b as { node?: unknown; item?: unknown }) : null
		const readsDropped = !!ref && typeof ref.node === "string" && dropped.has(ref.node)
		const readsList = foreachDropped && !!ref && "item" in ref
		if (readsDropped || readsList) cleared.push(name)
		else inputs[name] = b
	}
	const detached =
		cleared.length || foreachDropped
			? { id: node.id, name: typeof node.name === "string" && node.name ? node.name : null, inputs: cleared, foreach: foreachDropped }
			: null
	return { inputs, foreachDropped, detached }
}

/** One dropped block as text: its name (else its id) and, in brackets, its type. */
export function droppedBlockText(b: DroppedBlock): string {
	return `${visibleText(b.name || b.id)} (${visibleText(b.type)})`
}

/** One kept block that lost inputs, as text: its name (else its id), then each cleared input and its for-each list. */
export function detachedBlockText(d: DetachedBlock): string {
	const what = [...d.inputs.map(i => visibleText(i)), ...(d.foreach ? ["its for-each list"] : [])]
	return `${visibleText(d.name || d.id)}: ${what.join(", ")}`
}

function blocks(n: number): string {
	return `${n} block${n === 1 ? "" : "s"}`
}

function detachedSentence(n: number, detached: DetachedBlock[]): string {
	if (!detached.length) return ""
	return ` What read ${n === 1 ? "it" : "them"} was cleared: ${detached.map(detachedBlockText).join("; ")}.`
}

/**
 * The warning a load shows instead of "Loaded": every dropped block named, every input cleared because it read one, and
 * (only when a Save would replace the stored playbook, `overwrites`) that saving removes them from it.
 */
export function droppedLoadToast(pbName: string, dropped: DroppedBlock[], opts: { overwrites: boolean; detached?: DetachedBlock[] }): string {
	const n = dropped.length
	const list = dropped.map(droppedBlockText).join(", ")
	const it = n === 1 ? "it" : "them"
	const save = opts.overwrites ? ` Saving it would remove ${it} from the stored playbook; Save as a copy keeps the stored one as it is.` : ""
	return (
		`Loaded “${visibleText(pbName)}” without ${blocks(n)} this CoPilot no longer offers: ${list}. ` +
		`${n === 1 ? "It is" : "They are"} not on the canvas.${detachedSentence(n, opts.detached || [])}${save}`
	)
}

/** The confirmation a Save over the stored playbook asks first while blocks were dropped on load. */
export function droppedSaveConfirm(
	pbName: string,
	dropped: DroppedBlock[],
	detached: DetachedBlock[] = []
): { title: string; lines: string[]; positiveText: string; copyText: string } {
	const n = dropped.length
	return {
		title: `Save without ${blocks(n)}?`,
		lines: [
			`“${visibleText(pbName)}” was loaded without ${blocks(n)} this CoPilot no longer offers:`,
			...dropped.map(b => `• ${droppedBlockText(b)}`),
			...(detached.length ? [`The inputs that read ${n === 1 ? "it" : "them"} were cleared:`, ...detached.map(d => `• ${detachedBlockText(d)}`)] : []),
			`Saving replaces the stored playbook, so ${n === 1 ? "this block" : "these blocks"} and ${n === 1 ? "its" : "their"} connections would be removed from it. Save as copy keeps the stored one as it is.`
		],
		positiveText: "Save without them",
		copyText: "Save as copy"
	}
}

/**
 * RB-30: the warning a reopened run shows instead of "Opened run" when some of its blocks can't be drawn (their type
 * isn't one this CoPilot offers). A run is evidence of what ran, so it never says the blocks are "no longer offered":
 * it names each one, says the run's log still lists them, what read them was cleared on the canvas and, for a block
 * still waiting on a person (`waiting`), where to decide it.
 */
export function droppedRunToast(runId: string, dropped: DroppedBlock[], opts: { detached?: DetachedBlock[]; waiting?: DroppedBlock[] } = {}): string {
	const n = dropped.length
	const which = n === 1 ? `block ${droppedBlockText(dropped[0])}` : `${n} of this run's blocks: ${dropped.map(droppedBlockText).join(", ")}`
	const what = n === 1 ? "This CoPilot can't draw this run's " : "This CoPilot can't draw "
	const waiting = opts.waiting || []
	const w = waiting.length
	const waitText = w
		? ` ${waiting.map(droppedBlockText).join(", ")} ${w === 1 ? "is" : "are"} waiting for a decision: decide ${w === 1 ? "it" : "them"} from the Approvals queue.`
		: ""
	return (
		`Opened run ${visibleText(runId)}. ${what}${which}. ` +
		`${n === 1 ? "It is" : "They are"} not on the canvas; the run's log still lists ${n === 1 ? "it" : "them"}.` +
		`${detachedSentence(n, opts.detached || [])}${waitText}`
	)
}

/**
 * RB-30: what a load refused while the block library (GET /node-types) has no answer says: the catalogue's error first
 * (the API's message), then that nothing on the canvas changed, with Retry. Without the library every block would read
 * as one this CoPilot no longer offers, so nothing is opened until it loads.
 */
export function unloadedRefusal(
	subject: string,
	error: string | null
): { title: string; content: string; positiveText: "Retry"; negativeText: "Close" } {
	const why = error && error.trim() ? visibleText(error.trim().replace(/\.+$/, "")) : "The block library could not be read"
	return {
		title: `Couldn't open ${subject}`,
		content: `${why}. ${subject.charAt(0).toUpperCase()}${subject.slice(1)} isn't opened until the block library loads. Nothing on the canvas changed.`,
		positiveText: "Retry",
		negativeText: "Close"
	}
}
