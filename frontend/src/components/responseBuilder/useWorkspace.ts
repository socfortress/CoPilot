// The editor's two panes (SOAR_BUILDER_DESIGN.md sections 2.2, 2.4, 2.5 and 2.7): their widths, whether
// each is folded to its rail, which one is open over the canvas on a narrow window, and the maximized Data
// pane. One source of width per pane (usePaneWidth): the room each leaves is read live from the other.
//
// Stored per user in rb.layout.v1.<user>: `leftWidth`, `rightWidth`, `leftCollapsed`, `rightCollapsed`.
import type { Ref } from "vue"
import type { PaneSide } from "./workspace"
import { computed, ref, watch } from "vue"
import { RIGHT_PANE } from "./prefs"
import { usePaneWidth } from "./usePaneWidth"
import { CANVAS_MIN, OVERLAY_GAP, paneState, RAIL_WIDTH, rightCollapsedDefault, workspaceMode } from "./workspace"

export interface WorkspaceOptions {
	user: () => string
	/** The workspace's measured width (0 before it is measured). */
	bodyWidth: Ref<number>
	/** The window's width. */
	viewportWidth: Ref<number>
	/** Whether a run is loaded (the Data pane then starts open on a 1280–1439px window). */
	hasRun: () => boolean
}

export function useWorkspace(o: WorkspaceOptions) {
	const mode = computed(() => workspaceMode(o.viewportWidth.value, o.bodyWidth.value))
	const docked = computed(() => mode.value === "docked")
	const overlayOpen = ref<PaneSide | null>(null)
	const maximized = ref(false)

	// The Build pane's room depends on whether the Data pane is folded, whose flag lives in the Data pane's
	// handle (made below): set before anything reads it, since every width is computed lazily.
	let rightCollapsedRef: Ref<boolean | null> | null = null
	const rightCollapsed = computed(() => rightCollapsedDefault(rightCollapsedRef?.value ?? null, o.viewportWidth.value, o.hasRun()))

	const left = usePaneWidth(o.user, o.bodyWidth, {
		collapsedKey: "leftCollapsed",
		reserved: () => (docked.value ? (rightCollapsed.value ? RAIL_WIDTH : RIGHT_PANE.min) + CANVAS_MIN : 2 * RAIL_WIDTH + OVERLAY_GAP)
	})
	const leftCollapsed = computed(() => left.collapsed.value ?? false)
	/** What the Build pane takes beside the canvas: its width when docked and open, else its rail. */
	const leftOccupied = computed(() => (docked.value && !leftCollapsed.value ? left.effectiveWidth.value : RAIL_WIDTH))

	const right = usePaneWidth(o.user, o.bodyWidth, {
		key: "rightWidth",
		def: RIGHT_PANE.def,
		min: RIGHT_PANE.min,
		max: () => Math.max(RIGHT_PANE.min, Math.round(o.viewportWidth.value * 0.6)),
		ceiling: RIGHT_PANE.max,
		direction: -1,
		collapsedKey: "rightCollapsed",
		reserved: () => (docked.value ? leftOccupied.value + CANVAS_MIN : 2 * RAIL_WIDTH + OVERLAY_GAP)
	})
	rightCollapsedRef = right.collapsed

	const leftState = computed(() =>
		paneState({ mode: mode.value, side: "left", collapsed: leftCollapsed.value, overlayOpen: overlayOpen.value, maximized: maximized.value })
	)
	const rightState = computed(() =>
		paneState({ mode: mode.value, side: "right", collapsed: rightCollapsed.value, overlayOpen: overlayOpen.value, maximized: maximized.value })
	)
	const canMaximize = computed(() => docked.value && !rightCollapsed.value)

	function pane(side: PaneSide) {
		return side === "left" ? left : right
	}
	/** Opens a pane: unfolds it when docked, else opens it over the canvas (closing the other). */
	function expand(side: PaneSide) {
		if (docked.value) pane(side).setCollapsed(false)
		else overlayOpen.value = side
	}
	/** Folds a pane to its rail when docked, else closes its overlay. */
	function collapse(side: PaneSide) {
		if (docked.value) pane(side).setCollapsed(true)
		else overlayOpen.value = null
	}
	function toggleMaximize() {
		maximized.value = canMaximize.value ? !maximized.value : false
	}
	/** Makes sure a pane can be seen (the alert chip shows the run inputs). */
	function reveal(side: PaneSide) {
		const state = side === "left" ? leftState.value : rightState.value
		if (state === "rail") expand(side)
	}

	watch(mode, m => {
		if (m !== "docked") maximized.value = false
		if (m === "docked") overlayOpen.value = null
	})
	watch(rightCollapsed, c => {
		if (c) maximized.value = false
	})

	return {
		mode,
		docked,
		left,
		right,
		leftCollapsed,
		rightCollapsed,
		leftOccupied,
		leftState,
		rightState,
		overlayOpen,
		maximized,
		canMaximize,
		expand,
		collapse,
		toggleMaximize,
		reveal
	}
}

export type WorkspaceHandle = ReturnType<typeof useWorkspace>
