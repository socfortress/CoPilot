// A resizable pane's width (SOAR_BUILDER_DESIGN.md sections 2.5 and 4.2): dragged or keyed (←/→ by 16px,
// Home and End) between its minimum and maximum, double-click to reset, remembered per user in
// rb.layout.v1.<user>. The canvas always keeps its room: on a narrow window the pane shows narrower than
// the width stored, and the stored width comes back when the window widens.
//
// The editor's Build pane (380px, 300–640), its Data pane (440px, 340px to 60% of the window, D07) and the
// Apps page's list (D05) each use it under their own layout key, default and reserved room. A pane can also
// remember whether it is folded to its rail (`collapsedKey`).
import type { Ref } from "vue"
import { computed, ref } from "vue"
import { clampWidth, PANE_WIDTH, readLayout, readLayoutFlag, stepWidth, writeLayout } from "./prefs"

/** What the pane leaves beside it by default: a 320px side panel and at least 240px of canvas. */
export const PANE_RESERVED = 320 + 240

export interface PaneWidthOptions {
	/** The layout key the width is stored under (default `leftWidth`). */
	key?: string
	/** The width before anything is stored, and after a reset (default 380). */
	def?: number
	/** The narrowest the pane gets (default 300). */
	min?: number
	/** The widest it gets, a number or a getter re-read live (default 640). */
	max?: number | (() => number)
	/** The clamp a stored width is read with (default: `max` when it is a number, else 640). */
	ceiling?: number
	/** The room the pane always leaves beside it, a number or a getter (default PANE_RESERVED). */
	reserved?: number | (() => number)
	/** 1: the handle is on the pane's right edge; -1: on its left edge (a pane on the right). */
	direction?: 1 | -1
	/** The layout key a folded-to-its-rail flag is stored under; none when absent. */
	collapsedKey?: string
}

function resolve(v: number | (() => number)): number {
	return typeof v === "function" ? v() : v
}

export function usePaneWidth(user: () => string, bodyWidth: Ref<number>, opts: PaneWidthOptions = {}) {
	const key = opts.key ?? "leftWidth"
	const min = opts.min ?? PANE_WIDTH.min
	const maxOpt = opts.max ?? PANE_WIDTH.max
	const ceiling = opts.ceiling ?? (typeof maxOpt === "number" ? maxOpt : PANE_WIDTH.max)
	const direction = opts.direction ?? 1
	const reservedOpt = opts.reserved ?? PANE_RESERVED
	const def = clampWidth(opts.def ?? PANE_WIDTH.def, { def: opts.def ?? PANE_WIDTH.def, min, max: ceiling })
	const stored = readLayout(user())[key]
	const leftWidth = ref<number>(stored !== undefined && Number.isFinite(Number(stored)) ? clampWidth(stored, { def, min, max: ceiling }) : def)
	const resizing = ref(false)

	const maxNow = () => Math.max(min, resolve(maxOpt))
	const reservedNow = () => resolve(reservedOpt)

	const effectiveWidth = computed(() => {
		const room = bodyWidth.value ? bodyWidth.value - reservedNow() : Number.POSITIVE_INFINITY
		return Math.round(Math.min(leftWidth.value, maxNow(), Math.max(min, room)))
	})
	const minWidth = computed(() => min)
	const maxWidth = computed(() => maxNow())

	const collapsed = ref<boolean | null>(opts.collapsedKey ? (readLayoutFlag(user(), opts.collapsedKey) ?? null) : null)
	function setCollapsed(v: boolean) {
		collapsed.value = v
		if (opts.collapsedKey) writeLayout(user(), { [opts.collapsedKey]: v })
	}

	let resizeFrom: { x: number; width: number } | null = null

	function persist() {
		writeLayout(user(), { [key]: leftWidth.value })
	}
	function onResizeDown(e: PointerEvent) {
		try {
			;(e.currentTarget as HTMLElement | null)?.setPointerCapture?.(e.pointerId)
		} catch {
			// capture is a nicety; the drag works without it
		}
		resizeFrom = { x: e.clientX, width: effectiveWidth.value }
		resizing.value = true
	}
	function onResizeMove(e: PointerEvent) {
		if (!resizeFrom) return
		leftWidth.value = clampWidth(resizeFrom.width + direction * (e.clientX - resizeFrom.x), { def, min, max: maxNow() })
	}
	function onResizeUp() {
		if (!resizeFrom) return
		resizeFrom = null
		resizing.value = false
		persist()
	}
	function onResizeKey(e: KeyboardEvent) {
		const next = stepWidth(effectiveWidth.value, e.key, { min, max: maxNow(), step: PANE_WIDTH.step }, direction)
		if (next === null) return
		e.preventDefault()
		leftWidth.value = next
		persist()
	}
	function onResizeReset() {
		leftWidth.value = def
		persist()
	}

	return {
		leftWidth,
		/** The stored (wanted) width; the same ref as `leftWidth`. */
		width: leftWidth,
		effectiveWidth,
		minWidth,
		maxWidth,
		resizing,
		collapsed,
		setCollapsed,
		onResizeDown,
		onResizeMove,
		onResizeUp,
		onResizeKey,
		onResizeReset
	}
}

export type PaneWidthHandle = ReturnType<typeof usePaneWidth>
