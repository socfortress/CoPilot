// Putting a block on the Response Builder's canvas (SOAR_BUILDER_DESIGN.md section 4.5): from the Apps &
// Actions browser ("+", Enter, a double-click, a block tile) or by dropping a row on the canvas. Kept out
// of ResponseBuilder.vue so the merge order, the chaining, the selection and the drop's guards are tested.
//
// What a block starts with: its type's default bindings, overlaid with the entry's preset (the action,
// artifact, shell or playbook it runs, and that action's parameter defaults). An entry that isn't
// available is refused here, whatever gesture asked for it. A drop is accepted only when it carries the
// builder's own type and names an entry of the loaded catalogue: anything else, from any window, adds
// nothing.
import type { Ref } from "vue"
import type { CatalogEntry } from "./catalog"
import type { PaneSide, PaneState, WorkspaceMode } from "./workspace"
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { nanoid } from "nanoid"
import { ref } from "vue"
import { CARD_BOX, freeSpot, own } from "./blockView"
import { applyPreset, defaultBindings, ENTRY_MIME } from "./catalog"
import { RAIL_WIDTH } from "./workspace"

/** A block on the canvas, as the builder holds it. */
export interface BuilderNode {
	id: string
	type: string
	position: { x: number; y: number }
	data: {
		def: PlaybookNodeType
		bindings: Record<string, PlaybookBinding>
		result: any
		params: Record<string, string>
		// SOAR "for each": run this block once per item of an upstream node's list output.
		foreach?: { node: string; path?: string } | null
		// D09: the analyst's name for the block and whether they renamed it by hand (an auto name follows
		// the chosen action until then); `notes` are the analyst's free text, shown as a card icon.
		name?: string
		nameCustom?: boolean
		notes?: string
	}
}

export interface Point {
	x: number
	y: number
}

/** Where a dropped card's top-left sits relative to the pointer: its title lands under it. */
export const DROP_OFFSET: Readonly<Point> = { x: 152, y: 20 }
/** Where a drop lands when the canvas hasn't reported its viewport yet. */
export const FALLBACK_DROP: Readonly<Point> = { x: 80, y: 60 }

/**
 * Where an add from Apps & Actions or its documentation goes: after the selected block (the default and
 * "Add after"), or as a new root ("Add to playbook").
 */
export type AddWhere = "default" | "root" | "after"

/**
 * Whether any part of a block's box (at `pos`, flow coordinates) is outside the visible canvas: the
 * viewport's pan and zoom over a pane of `dims` screen pixels.
 */
export function outsideView(
	pos: Point,
	box: { w: number; h: number },
	viewport: { x: number; y: number; zoom: number },
	dims: { width: number; height: number }
): boolean {
	const zoom = viewport.zoom || 1
	const left = pos.x * zoom + viewport.x
	const top = pos.y * zoom + viewport.y
	return left < 0 || top < 0 || left + box.w * zoom > dims.width || top + box.h * zoom > dims.height
}

/** DE-5c: the screen pixels a card keeps from the canvas's edge once panned into view. */
export const REVEAL_MARGIN = 16
/**
 * DE-5c: the canvas's own toolbar (CanvasToolbar's .rb-ct: 12px from the bottom-left corner, about 36px tall) plus a
 * gap, kept clear at the canvas's foot so a revealed card's action row never lands under it.
 */
export const CANVAS_TOOLBAR_SAFE = 56

/** DE-5c: screen pixels covered at each edge of the canvas (a pane over it, its toolbar, the window's foot). */
export interface RevealInsets {
	top: number
	right: number
	bottom: number
	left: number
}

/**
 * DE-5c: what the pane a card opens will cover of the canvas once it is open, so the card is revealed where it will
 * still be seen. Docked: a pane on its rail takes its width beside the canvas, which narrows the canvas from its right
 * edge in the canvas's own coordinates (Vue Flow's origin stays at the canvas's left edge, whichever pane opens); an
 * open docked pane changes nothing. Overlay: the pane floats over the canvas from its own side, at most the canvas's
 * width. Null when the pane will cover the whole canvas (a sheet, the maximized Data pane): nothing to reveal.
 */
export function paneCover(o: { mode: WorkspaceMode; side: PaneSide; state: PaneState; paneWidth: number; canvasWidth: number }): Partial<RevealInsets> | null {
	if (o.mode === "sheet" || o.state === "sheet" || o.state === "maximized") return null
	const width = Number.isFinite(o.paneWidth) ? Math.max(0, o.paneWidth) : 0
	if (o.mode === "docked" || (o.mode === "split" && o.side === "left")) return o.state === "rail" ? { right: Math.max(0, width - RAIL_WIDTH) } : {}
	// split: the right pane opens from the workspace's edge, over its own rail, so it covers that much less of the canvas
	const over = o.mode === "split" ? Math.max(0, width - RAIL_WIDTH) : width
	const covered = Math.min(over, Math.max(0, o.canvasWidth))
	return o.side === "left" ? { left: covered } : { right: covered }
}

/**
 * DE-5c: the viewport that brings a block's whole box (at `pos`, flow coordinates) into the visible canvas with
 * the smallest pan at the same zoom; null when it is already fully visible, or when the pane has no size yet.
 * `inset` is what covers each edge (a pane, the toolbar); the visible part is what is left. The card lands `margin`
 * screen pixels inside the edge it was past, less when only a smaller margin lets it fit. A card bigger than the
 * visible part on an axis stays put while one of its ends is visible there (the analyst's click point never jumps
 * away); when neither end is, its top (or left) edge is brought to the visible part's start, so its header shows.
 */
export function panToReveal(
	pos: Point,
	box: { w: number; h: number },
	viewport: { x: number; y: number; zoom: number },
	dims: { width: number; height: number },
	margin: number = REVEAL_MARGIN,
	inset: Partial<RevealInsets> = {}
): { x: number; y: number } | null {
	const zoom = viewport.zoom || 1
	if (!(dims.width > 0) || !(dims.height > 0)) return null
	const edge = (v: number | undefined) => (v !== undefined && Number.isFinite(v) ? Math.max(0, v) : 0)
	const delta = (p: number, size: number, offset: number, dim: number, before: number, after: number) => {
		const lo = edge(before)
		const hi = dim - edge(after)
		const avail = hi - lo
		if (!(avail > 0)) return 0
		const start = p * zoom + offset
		const extent = size * zoom
		const end = start + extent
		if (start >= lo && end <= hi) return 0
		if (extent <= avail) {
			const m = Math.max(0, Math.min(margin, (avail - extent) / 2))
			return start < lo ? lo + m - start : hi - m - end
		}
		const startSeen = start >= lo && start < hi
		const endSeen = end > lo && end <= hi
		if (startSeen || endSeen) return 0
		return lo - start
	}
	const dx = delta(pos.x, box.w, viewport.x, dims.width, inset.left ?? 0, inset.right ?? 0)
	const dy = delta(pos.y, box.h, viewport.y, dims.height, inset.top ?? 0, inset.bottom ?? 0)
	if (dx === 0 && dy === 0) return null
	return { x: viewport.x + dx, y: viewport.y + dy }
}

export interface AddPreset {
	bindings: Record<string, PlaybookBinding>
	params: Record<string, string>
}

export interface PlacementOptions {
	nodes: Ref<BuilderNode[]>
	selectedId: Ref<string | null>
	defByType: () => Record<string, PlaybookNodeType>
	byKey: () => ReadonlyMap<string, CatalogEntry>
	/** Draws a flow edge (the builder's own, which picks a Decision's branch). */
	connect: (source: string, target: string) => void
	/** Screen to canvas coordinates, or null while the canvas isn't ready. */
	toFlow: (p: Point) => Point | null
	warn: (text: string) => void
	/** After a block is added (the builder loads the picker its inspector needs). */
	onAdded?: (def: PlaybookNodeType) => void
	/** After an entry's block is added (Recently used). */
	noteUsed?: (key: string) => void
	newId?: () => string
}

export function carriesEntry(e: Pick<DragEvent, "dataTransfer">): boolean {
	return !!e.dataTransfer && Array.from(e.dataTransfer.types || []).includes(ENTRY_MIME)
}

export function useBlockPlacement(o: PlacementOptions) {
	const newId = o.newId ?? (() => nanoid(6))
	let addIndex = 0
	/** Nested dragenter count over the canvas: its drop outline shows while it is above 0. */
	const dropDepth = ref(0)

	function occupied(): Point[] {
		return o.nodes.value.map(n => n.position)
	}

	/**
	 * Adds a block: its default bindings, overlaid with the preset. At `position` when dropped; after the
	 * block `after` names (below it, with a flow edge) when one is given; else in the next free spot of the
	 * grid. The new block is selected. Returns its id.
	 */
	function addNode(def: PlaybookNodeType, opts: { preset?: AddPreset; after?: string | null; position?: Point } = {}): string {
		const bindings: Record<string, PlaybookBinding> = { ...defaultBindings(def), ...(opts.preset?.bindings || {}) }
		const params: Record<string, string> = { ...(opts.preset?.params || {}) }
		const id = newId()
		const prev = opts.after ? o.nodes.value.find(n => n.id === opts.after) : undefined
		let position: Point
		if (opts.position) {
			position = { x: Math.round(opts.position.x), y: Math.round(opts.position.y) }
		} else if (prev) {
			position = freeSpot({ x: prev.position.x, y: prev.position.y + CARD_BOX.h }, occupied(), CARD_BOX)
		} else {
			const col = addIndex % 3
			const row = Math.floor(addIndex / 3)
			position = freeSpot({ x: 80 + col * CARD_BOX.w, y: 60 + row * CARD_BOX.h }, occupied(), CARD_BOX)
			addIndex++
		}
		o.nodes.value.push({ id, type: "playbook", position, data: { def, bindings, result: null, params, foreach: null } })
		if (prev) o.connect(prev.id, id)
		o.selectedId.value = id
		o.onAdded?.(def)
		return id
	}

	/**
	 * Adds a catalogue entry's preset block and records it in Recently used; null when refused. `after`
	 * names the block to chain it after (null: a new root); left out, it follows the selected block.
	 */
	function addEntry(entry: CatalogEntry, opts: { position?: Point; after?: string | null } = {}): string | null {
		if (!entry.available) {
			o.warn(entry.unavailableReason || "This action is not available on this deployment")
			return null
		}
		const def = own(o.defByType(), entry.nodeType)
		if (!def) {
			o.warn("This block type is no longer offered")
			return null
		}
		// a drop lands where it was dropped, never chained to the selected block
		const after = opts.position ? null : opts.after !== undefined ? opts.after : o.selectedId.value
		const id = addNode(def, { preset: applyPreset(entry), position: opts.position, after })
		o.noteUsed?.(entry.key)
		return id
	}

	function onCanvasDragEnter(e: DragEvent) {
		if (carriesEntry(e)) dropDepth.value++
	}
	function onCanvasDragLeave(e: DragEvent) {
		if (carriesEntry(e) && dropDepth.value > 0) dropDepth.value--
	}
	function onCanvasDragOver(e: DragEvent) {
		if (!carriesEntry(e) || !e.dataTransfer) return
		e.preventDefault()
		e.dataTransfer.dropEffect = "copy"
	}
	/** A dropped row: the entry its key names, at the drop point. Returns the new block's id, or null. */
	function onCanvasDrop(e: DragEvent): string | null {
		dropDepth.value = 0
		if (!carriesEntry(e) || !e.dataTransfer) return null
		e.preventDefault()
		const key = e.dataTransfer.getData(ENTRY_MIME)
		const entry = typeof key === "string" && key ? o.byKey().get(key) : undefined
		if (!entry) return null
		const p = o.toFlow({ x: e.clientX, y: e.clientY }) ?? FALLBACK_DROP
		return addEntry(entry, { position: { x: p.x - DROP_OFFSET.x, y: p.y - DROP_OFFSET.y } })
	}
	/** A drag cancelled (Escape, dropped elsewhere) never fires the canvas's own drop: clear its outline. */
	function endDrag() {
		dropDepth.value = 0
	}

	return {
		addNode,
		addEntry,
		dropDepth,
		onCanvasDragEnter,
		onCanvasDragLeave,
		onCanvasDragOver,
		onCanvasDrop,
		endDrag,
		/** The grid's next free slot follows the blocks already placed (after a load or clear). */
		setAddIndex: (n: number) => {
			addIndex = Math.max(0, Math.floor(n))
		}
	}
}
