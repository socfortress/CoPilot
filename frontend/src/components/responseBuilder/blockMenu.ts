// The block menu's curated SOAR structure (D11, SOAR_BUILDER_DESIGN.md section 8.3), as pure data. The
// rows are the shape only — id, key cap, kind and which node type (or picker scope) each stands for. The
// label, description, icon and hue are resolved from the catalogue's node entries at runtime (useBuilder's
// blockMenuItems), so the menu is the node registry's view and never drifts from it.

/**
 * A row either drops a block directly (`type`), opens the Add browser to pick one (`picker`), or opens a
 * child list (`submenu`).
 */
export type BlockMenuKind = "picker" | "type" | "submenu"

export interface BlockMenuRow {
	/** Stable id (also the availability key). */
	id: string
	/** The key cap shown on the right (section 8.5). */
	key: string
	kind: BlockMenuKind
	/** For a `type` row: the node registry type its `node:<type>` catalogue entry resolves. */
	nodeType?: string
	/** For a `picker` row: the block type whose specific action/playbook is chosen in the Add browser. */
	scope?: string
	/** For a `submenu` row: its child rows. */
	children?: BlockMenuRow[]
}

/**
 * A resolved menu row the BlockMenu renders: a direct block (`type`), the Add-browser picker (`picker`), or
 * the Utility flyout (`submenu`). Its label/description/icon/hue are filled from the catalogue at runtime.
 */
export interface BlockMenuItem {
	id: string
	key: string
	kind: BlockMenuKind
	label: string
	description: string
	icon: string
	hue: string
	type?: string
	scope?: string
	children?: BlockMenuItem[]
}

export const BLOCK_MENU_ROWS: readonly BlockMenuRow[] = [
	{ id: "action", key: "1", kind: "picker", scope: "copilot_action" },
	{ id: "playbook", key: "2", kind: "picker", scope: "subplaybook" },
	{
		id: "utility",
		key: "4",
		kind: "submenu",
		children: [
			{ id: "extract", key: "1", kind: "type", nodeType: "extract" },
			{ id: "merge", key: "2", kind: "type", nodeType: "merge" },
			{ id: "join", key: "3", kind: "type", nodeType: "join" }
		]
	},
	{ id: "filter", key: "5", kind: "type", nodeType: "filter" },
	{ id: "decision", key: "6", kind: "type", nodeType: "decision" },
	{ id: "format", key: "7", kind: "type", nodeType: "format" },
	{ id: "prompt", key: "8", kind: "type", nodeType: "prompt" }
]

/**
 * Whether each `type` row's `node:<type>` entry is present in the catalogue. A row an older backend doesn't
 * offer (its node type missing) is marked unavailable, so the menu drops it rather than offering a dead row.
 */
export function menuRowAvailability(byKey: ReadonlyMap<string, unknown>): Record<string, boolean> {
	const out: Record<string, boolean> = {}
	const walk = (rows: readonly BlockMenuRow[]) => {
		for (const r of rows) {
			if (r.kind === "type" && r.nodeType) out[r.id] = byKey.has(`node:${r.nodeType}`)
			if (r.children) walk(r.children)
		}
	}
	walk(BLOCK_MENU_ROWS)
	return out
}

// RB-32: where the menu and its Utility flyout sit, as pure arithmetic over the viewport (no DOM here). The menu
// keeps inside the window whatever its measured height: below the anchor when it fits, flipped above it when it
// doesn't, else pinned inside the viewport, where it scrolls (BlockMenu's `.rb-bm` is capped at the window, overflow-y: auto).

/** The menu's width (and the flyout's), the gap kept from the window's edges, and the gap beside the parent. */
export const BLOCK_MENU_WIDTH = 300
export const BLOCK_MENU_MARGIN = 8
export const BLOCK_MENU_GAP = 6

export interface MenuPlacementInput {
	/** The anchor: where the "+" or the dropped connection opened the menu (viewport px). */
	x: number
	y: number
	width: number
	/** The menu's natural height (measured, or an estimate before it renders). */
	height: number
	vw: number
	vh: number
	margin?: number
}

export interface MenuPlacement {
	left: number
	top: number
	/** The most the menu may take (the CSS caps it the same way): it scrolls inside beyond this. */
	heightLimit: number
}

function clamp(v: number, lo: number, hi: number): number {
	return Math.min(Math.max(v, lo), Math.max(lo, hi))
}

export function placeBlockMenu(i: MenuPlacementInput): MenuPlacement {
	const margin = i.margin ?? BLOCK_MENU_MARGIN
	const heightLimit = Math.max(0, i.vh - 2 * margin)
	const h = Math.min(i.height, heightLimit)
	const left = clamp(i.x, margin, i.vw - i.width - margin)
	// an anchor outside the window (a drop past its edge) is read at the nearest edge
	const anchor = clamp(i.y, margin, i.vh - margin)
	let top: number
	if (anchor + h <= i.vh - margin) top = anchor
	else if (anchor - h >= margin) top = anchor - h
	else top = Math.max(margin, i.vh - margin - h)
	return { left, top, heightLimit }
}

export type FlyoutSide = "right" | "left" | "below" | "above"

export interface FlyoutPlacementInput {
	parentLeft: number
	parentTop: number
	parentWidth: number
	/** The parent's rendered height (capped to the viewport like the menu). */
	parentHeight: number
	/** The top of the row that opened the flyout (Utility), so it opens level with it. */
	rowTop: number
	width: number
	height: number
	vw: number
	vh: number
	gap?: number
	margin?: number
}

export interface FlyoutPlacement {
	left: number
	top: number
	side: FlyoutSide
}

/**
 * The flyout beside its parent: on the right when there is room, else on the left, never on top of the parent. In a
 * window too narrow for two menus side by side it goes below the parent (or above), and only when neither fits does
 * it pin inside the viewport (labelled "below"), the one case an overlap can't be avoided.
 */
export function placeFlyout(i: FlyoutPlacementInput): FlyoutPlacement {
	const gap = i.gap ?? BLOCK_MENU_GAP
	const margin = i.margin ?? BLOCK_MENU_MARGIN
	const h = Math.min(i.height, Math.max(0, i.vh - 2 * margin))
	const sideTop = clamp(i.rowTop, margin, i.vh - margin - h)
	const right = i.parentLeft + i.parentWidth + gap
	if (right + i.width <= i.vw - margin) return { left: right, top: sideTop, side: "right" }
	const left = i.parentLeft - gap - i.width
	if (left >= margin) return { left, top: sideTop, side: "left" }
	const stackLeft = clamp(i.parentLeft, margin, i.vw - i.width - margin)
	const below = i.parentTop + i.parentHeight + gap
	if (below + h <= i.vh - margin) return { left: stackLeft, top: below, side: "below" }
	const above = i.parentTop - gap - h
	if (above >= margin) return { left: stackLeft, top: above, side: "above" }
	return { left: stackLeft, top: Math.max(margin, i.vh - margin - h), side: "below" }
}
