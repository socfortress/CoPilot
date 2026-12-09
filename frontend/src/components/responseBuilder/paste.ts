// Copy and paste of blocks for the Response Builder (D19). Pure and Vue-free: the builder hands it the current
// nodes/edges and the selection, it keeps the selection with only its INTERNAL edges and bindings, and on paste
// it remaps every internal reference to fresh ids, keeps a reference to a block that is still on the canvas,
// clears a dangling one (and counts it), renumbers the names and offsets the positions to the cursor. A
// reference to an uncopied block is kept only when pasting into the SAME canvas it was copied from (a canvas
// token, regenerated on every load / clear / run opened): templates reuse short ids ("vt", "cm"), so another
// canvas's block with the same id is never taken for it. The clipboard lives in memory, mirrored to
// localStorage through prefs.ts under a PER-USER key, and both are scoped to the user who copied (a copied
// block can carry a customer's hostnames, IOCs and command text): another analyst on the same browser never
// reads it, and the builder clears it at logout. The engine runs on ids, never names, so a remapped copy is sound.
import { nextName } from "./blockNames"
import { optionalKeys } from "./optionalBindings"
import { clipboardKey, readJson, removeKey, writeJson } from "./prefs"

/** The editable shape of one copied block (its live result is never copied). */
export interface ClipboardNode {
	id: string
	type: string
	position: { x: number; y: number }
	bindings: Record<string, unknown>
	foreach: { node: string; path?: string } | null
	params: Record<string, string>
	name: string | null
	notes: string | null
}

export interface ClipboardEdge {
	source: string
	target: string
	branch: string | null
}

export interface Clipboard {
	nodes: ClipboardNode[]
	edges: ClipboardEdge[]
	/** The selection's top-left, so a paste lands the whole shape under the cursor keeping its layout. */
	anchor: { x: number; y: number }
	/** The canvas it was copied from: a reference to an uncopied block survives only a paste into that canvas. */
	canvas?: string
}

/** A block the paste produced: a builder FlowNode's data but for its def (the caller resolves it by type). */
export interface RemappedNode {
	id: string
	type: string
	position: { x: number; y: number }
	bindings: Record<string, unknown>
	foreach: { node: string; path?: string } | null
	params: Record<string, string>
	name: string
	notes: string | null
}

export interface PasteResult {
	nodes: RemappedNode[]
	edges: ClipboardEdge[]
	/** How many bindings pointed at a block that was neither copied nor still on the canvas (cleared with a note). */
	cleared: number
	/** Which inputs were cleared: the pasted block's new name and the input ("for each" for a for-each). */
	clearedInputs: { block: string; input: string }[]
}

/** The pre-review global key: never written any more, removed whenever a clipboard is cleared. */
const LEGACY_CLIP_KEY = "rb.clipboard.v1"

/** A deep, order-preserving copy of a plain JSON value. */
function cloneJson<T>(value: T): T {
	try {
		return JSON.parse(JSON.stringify(value)) as T
	} catch {
		return value
	}
}

/**
 * Build a clipboard from a selection: each selected block's editable shape, only the edges whose BOTH ends are
 * selected (so a branch out to an uncopied block is dropped, not left dangling), and the selection's top-left.
 */
export function buildClipboard(nodes: ClipboardNode[], edges: ClipboardEdge[], selectedIds: Iterable<string>, canvas?: string): Clipboard {
	const sel = new Set(selectedIds)
	const picked = nodes.filter(n => sel.has(n.id))
	const anchor = picked.length
		? { x: Math.min(...picked.map(n => n.position.x)), y: Math.min(...picked.map(n => n.position.y)) }
		: { x: 0, y: 0 }
	return {
		nodes: picked.map(n => ({
			id: n.id,
			type: n.type,
			position: { x: n.position.x, y: n.position.y },
			bindings: cloneJson(n.bindings ?? {}),
			foreach: n.foreach ? { node: n.foreach.node, path: n.foreach.path } : null,
			params: cloneJson(n.params ?? {}),
			name: n.name ?? null,
			notes: n.notes ?? null
		})),
		edges: edges.filter(e => sel.has(e.source) && sel.has(e.target)).map(e => ({ source: e.source, target: e.target, branch: e.branch })),
		anchor,
		...(canvas ? { canvas } : {})
	}
}

/**
 * The blocks a copy or a delete acts on. Vue Flow's own selection (a Shift-box or Ctrl/Cmd-click) counts only
 * when it holds the block the builder shows as selected, or when nothing is: code that moves the selection
 * (an add, a paste, arrow navigation, Go to, an undo) sets only `selectedId`, so a Vue Flow selection that no
 * longer holds it is stale and must never be the one deleted. Start and End are never part of it.
 */
export function effectiveSelection(flowSelected: string[], selectedId: string | null, isTerminal: (id: string) => boolean): string[] {
	const fromFlow = flowSelected.filter(id => !isTerminal(id))
	if (fromFlow.length && (!selectedId || flowSelected.includes(selectedId))) return fromFlow
	return selectedId && !isTerminal(selectedId) ? [selectedId] : []
}

/** The auto-name slug of a copied block: its name without a trailing `_N`, else its type. */
function baseSlug(name: string | null, type: string): string {
	const base = (name ?? "").replace(/_\d+$/, "")
	return base || type
}

/**
 * A single binding value remapped for the paste: an internal NodeRef re-pointed to the copied block's new id, a
 * reference to a block STILL on the canvas kept as-is, a dangling reference cleared to an empty literal. Returns
 * the remapped value and whether a reference was cleared.
 */
function remapBinding(value: unknown, idMap: Map<string, string>, existingIds: Set<string>): { value: unknown; cleared: boolean } {
	if (value && typeof value === "object" && "node" in (value as Record<string, unknown>)) {
		const ref = value as { node: string; path?: string }
		// CF-8: an optional binding keeps its optional / default, exactly as copied
		const keep = optionalKeys(value)
		if (idMap.has(ref.node)) return { value: { node: idMap.get(ref.node) as string, path: ref.path ?? "", ...keep }, cleared: false }
		if (existingIds.has(ref.node)) return { value: { node: ref.node, path: ref.path ?? "", ...keep }, cleared: false }
		return { value: "", cleared: true }
	}
	return { value, cleared: false }
}

/** PB-11: a "current item" binding (`{item: ...}`, never a NodeRef). */
function isItemBinding(v: unknown): boolean {
	return !!v && typeof v === "object" && "item" in v && !("node" in v)
}

/**
 * Remap a clipboard onto the canvas: fresh ids (via `newId`), every internal NodeRef and for-each re-pointed, a
 * reference to a still-existing uncopied block kept, a dangling one cleared (and counted), names renumbered with
 * `nextName` seeded by `taken` (accumulating, so pasted blocks never collide with each other or the canvas), and
 * positions translated so the clipboard's anchor lands at `at`.
 */
export function remapClipboard(
	clip: Clipboard,
	opts: { existingIds: Set<string>; newId: () => string; taken: Set<string>; at: { x: number; y: number }; canvas?: string }
): PasteResult {
	const { newId, taken, at } = opts
	// Another canvas (or a clipboard without a token): no uncopied block counts as "still there".
	const sameCanvas = !!clip.canvas && clip.canvas === opts.canvas
	const existingIds = sameCanvas ? opts.existingIds : new Set<string>()
	const idMap = new Map<string, string>()
	for (const n of clip.nodes) idMap.set(n.id, newId())
	let cleared = 0
	const clearedInputs: { block: string; input: string }[] = []
	const nodes: RemappedNode[] = clip.nodes.map(n => {
		const name = nextName(baseSlug(n.name, n.type), taken)
		taken.add(name.toLowerCase())
		const bindings: Record<string, unknown> = {}
		for (const [k, v] of Object.entries(n.bindings ?? {})) {
			const r = remapBinding(v, idMap, existingIds)
			if (r.cleared) {
				cleared++
				clearedInputs.push({ block: name, input: k })
			}
			bindings[k] = r.value
		}
		// A for-each loops over an upstream node's output: re-point it the same way, drop it when it dangles.
		let foreach: { node: string; path?: string } | null = null
		if (n.foreach) {
			if (idMap.has(n.foreach.node)) {
				foreach = { node: idMap.get(n.foreach.node) as string, path: n.foreach.path }
			} else if (existingIds.has(n.foreach.node)) {
				foreach = { node: n.foreach.node, path: n.foreach.path }
			} else {
				cleared++
				clearedInputs.push({ block: name, input: "for each" })
				// PB-11: with the loop gone, a "current item" binding reads nothing (the server refuses it:
				// itemref_without_foreach), so it is cleared and named too, as removeBlocks does (graphOps.ts)
				for (const [k, v] of Object.entries(bindings)) {
					if (isItemBinding(v)) {
						bindings[k] = ""
						cleared++
						clearedInputs.push({ block: name, input: k })
					}
				}
			}
		}
		return {
			id: idMap.get(n.id) as string,
			type: n.type,
			position: { x: Math.round(at.x + (n.position.x - clip.anchor.x)), y: Math.round(at.y + (n.position.y - clip.anchor.y)) },
			bindings,
			foreach,
			params: cloneJson(n.params ?? {}),
			name,
			notes: n.notes ?? null
		}
	})
	const edges: ClipboardEdge[] = clip.edges
		.filter(e => idMap.has(e.source) && idMap.has(e.target))
		.map(e => ({ source: idMap.get(e.source) as string, target: idMap.get(e.target) as string, branch: e.branch }))
	return { nodes, edges, cleared, clearedInputs }
}

// --- the in-memory clipboard, mirrored to localStorage (memory is primary, so a blocked store still works) ----
// Both are scoped to the user who copied: memory remembers whose it is, and storage is keyed per user.
let memoryClip: { user: string; clip: Clipboard } | null = null

function isClipboard(v: unknown): v is Clipboard {
	if (!v || typeof v !== "object") return false
	const c = v as Record<string, unknown>
	return Array.isArray(c.nodes) && Array.isArray(c.edges) && !!c.anchor && typeof c.anchor === "object"
}

/** Put `user`'s clipboard in memory and mirror it to their own key (prefs.ts falls back to memory if the store throws). */
export function setClipboard(clip: Clipboard, user: string): void {
	memoryClip = { user, clip }
	writeJson(clipboardKey(user), clip)
}

/** `user`'s clipboard: the in-memory copy when it is theirs, else a valid one stored under their key, else null. */
export function getClipboard(user: string): Clipboard | null {
	if (memoryClip && memoryClip.user === user) return memoryClip.clip
	return readJson<Clipboard | null>(clipboardKey(user), (v): v is Clipboard | null => v === null || isClipboard(v), null)
}

/** Forget `user`'s clipboard (at logout): the memory copy, their stored key, and the old global key. */
export function clearClipboard(user: string): void {
	if (memoryClip && memoryClip.user === user) memoryClip = null
	removeKey(clipboardKey(user))
	removeKey(LEGACY_CLIP_KEY)
}

/** Forget the in-memory clipboard (tests). */
export function resetClipboardMemory(): void {
	memoryClip = null
}
