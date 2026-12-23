<template>
	<!-- Docked: the pane at its width, with the resize handle on its inner edge. The fold control is not here: each
	     pane puts PaneFoldButton in its own header row, from what this pane provides (PANE_FOLD_KEY). -->
	<div
		v-if="state === 'docked'"
		ref="dockedEl"
		class="rb-pane rb-pane-docked"
		:class="`rb-pane-docked-${side}`"
		:style="{ width: `${pane.effectiveWidth.value}px` }"
	>
		<template v-if="side === 'left'">
			<div class="rb-pane-inner"><slot /></div>
			<PaneResizeHandle :pane :label="`Resize the ${label}`" />
		</template>
		<template v-else>
			<PaneResizeHandle :pane :label="`Resize the ${label}`" />
			<div class="rb-pane-inner"><slot /></div>
		</template>
	</div>

	<!-- Rail: a 40px strip with the pane's icon and a vertical label; either opens it. RB-41: inert while the other pane's
	     sheet covers it. -->
	<div v-else-if="state === 'rail'" class="rb-pane rb-rail" :class="`rb-rail-${side}`" :inert="covered || undefined">
		<button ref="railIcon" class="rb-rail-icon" :title="`Show ${label}`" :aria-label="`Show ${label}`" @click="unfold">
			<Icon :name="icon" :size="17" />
		</button>
		<button class="rb-rail-label" :title="`Show ${label}`" @click="unfold">
			<span>{{ label }}</span>
		</button>
	</div>

	<!-- Floating: an overlay or full-height sheet over the canvas, or the maximized Data pane filling it. RB-41: named by the
	     pane's label; a sheet is a dialog over the canvas (made inert behind it), without aria-modal since the top bar
	     above it stays usable; the overlay and the maximized pane are regions. -->
	<div
		v-else
		ref="floatEl"
		class="rb-pane rb-pane-float"
		:class="`st-${state} side-${side}`"
		:style="floatStyle"
		tabindex="-1"
		:role="state === 'sheet' ? 'dialog' : 'region'"
		:aria-label="label"
	>
		<!-- the right pane closes from its own header (DataPanel, board A8): one Close, never two -->
		<div v-if="state !== 'maximized' && side === 'left'" class="rb-float-bar">
			<Icon :name="icon" :size="14" />
			<span class="rb-float-name">{{ label }}</span>
			<button class="rb-float-close" :title="`Close ${label}`" :aria-label="`Close ${label}`" @click="ws.collapse(side)">
				<Icon name="carbon:close" :size="16" />
			</button>
		</div>
		<div class="rb-pane-inner"><slot /></div>
	</div>
</template>

<script setup lang="ts">
// A dockable, resizable pane (SOAR_BUILDER_DESIGN.md sections 2.2, 2.5): the Build pane (left) and the Data
// pane (right). It renders itself from the PaneState useWorkspace computes — docked at its own width, folded
// to a 40px rail, floated over the canvas on a narrow window, or (the Data pane) maximized over the canvas.
// The slot is the pane's content (BuildPane / DataPanel); the resize handle, rail and overlay are this file's.
// The fold control lives in each pane's header (PaneFoldButton, DE-1): a docked pane provides what folding it
// takes, so the control never floats over the header's own buttons.
import type { CSSProperties } from "vue"
import type { PaneFold } from "./paneFold"
import type { PaneWidthHandle } from "./usePaneWidth"
import type { WorkspaceHandle } from "./useWorkspace"
import type { PaneSide, PaneState } from "./workspace"
import { computed, nextTick, provide, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { PANE_FOLD_KEY } from "./paneFold"
import PaneResizeHandle from "./PaneResizeHandle.vue"
import { coverFocusTarget, focusStranded, OVERLAY_GAP, RAIL_WIDTH } from "./workspace"

const props = defineProps<{
	side: PaneSide
	pane: PaneWidthHandle
	state: PaneState
	ws: WorkspaceHandle
	/** The rail icon. */
	icon: string
	/** The pane's name (rail label, overlay title, resize-handle label). */
	label: string
	/** RB-41: the other pane's sheet covers this pane's rail (it is then inert). */
	covered?: boolean
}>()

const dockedEl = ref<HTMLElement | null>(null)
const railIcon = ref<HTMLButtonElement | null>(null)
const floatEl = ref<HTMLElement | null>(null)

// Keyboard focus follows the pane (DE-1): Hide unmounts the focused button, so focus moves to the rail's Show;
// Show puts it back on the pane's Hide (docked) or Close (floating). Only a fold or unfold asked for here moves
// focus: a pane that folds because the window narrowed never takes it.
let focusAfter: "rail" | "pane" | null = null
function move(want: "rail" | "pane", act: () => void) {
	focusAfter = want
	act()
	// the workspace changes state synchronously, so the watcher below reads the flag in this tick's flush; a
	// request that changed nothing must not move focus at some later, unrelated change
	nextTick(() => {
		focusAfter = null
	})
}
function fold() {
	move("rail", () => props.ws.collapse(props.side))
}
function unfold() {
	move("pane", () => props.ws.expand(props.side))
}
// RB-41: with no fold or unfold asked for here, focus that a sheet or the maximized pane left stranded (on a block under
// it, or on a control that unmounted) moves into the floating pane as it covers the canvas, and back to the rail or the
// docked pane's own control as it stops. Esc's closeOverlayByEscape queues its nextTick first and returns focus to the
// card that opened the pane, so this step then finds focus set and leaves it. An overlay never takes focus (DE-5b).
watch(
	() => props.state,
	async (state, prev) => {
		const want = focusAfter
		focusAfter = null
		await nextTick()
		if (want) {
			if (want === "rail" && state === "rail") railIcon.value?.focus()
			else if (want === "pane" && state === "docked") dockedEl.value?.querySelector<HTMLElement>(".rb-pane-fold")?.focus()
			else if (want === "pane") floatEl.value?.querySelector<HTMLElement>(".rb-float-close")?.focus()
			return
		}
		if (typeof document === "undefined") return
		const target = coverFocusTarget({ prev, state, stranded: focusStranded(document.activeElement, document.body) })
		if (target === "float") {
			const float = floatEl.value
			// a sheet's Close, wherever the pane draws it; the maximized pane has none, but its Restore
			const into = float?.querySelector<HTMLElement>(".rb-float-close") ?? float?.querySelector<HTMLElement>("[data-rb-cover-focus]") ?? float
			into?.focus()
		} else if (target === "rail") {
			railIcon.value?.focus()
		} else if (target === "docked") {
			const docked = dockedEl.value
			const back = docked?.querySelector<HTMLElement>("[data-rb-cover-focus]") ?? docked?.querySelector<HTMLElement>(".rb-pane-fold")
			back?.focus()
		}
	}
)

// Only a docked pane offers Hide in its header: a floating pane has its Close (the left one's bar, the right one's own
// header), the maximized Data
// pane its Restore, and the rail its Show.
provide(
	PANE_FOLD_KEY,
	computed<PaneFold | null>(() => (props.state === "docked" ? { side: props.side, label: props.label, collapse: fold } : null))
)

// Where a floating pane sits over the canvas: an overlay beside its rail, a sheet filling the rest, or the
// maximized Data pane from the Build pane's right edge to the window's.
const floatStyle = computed<CSSProperties>(() => {
	const width = `${props.pane.effectiveWidth.value}px`
	if (props.state === "maximized") {
		return { left: `${props.ws.leftOccupied.value}px`, right: "0", top: "0", bottom: "0" }
	}
	if (props.state === "sheet") {
		return { left: `${RAIL_WIDTH}px`, right: "0", top: "0", bottom: "0" }
	}
	// split: the right pane opens over the canvas from the workspace's right edge (over its own rail)
	if (props.ws.mode?.value === "split" && props.side === "right") {
		return { right: "0", top: "0", bottom: "0", width, maxWidth: `calc(100% - ${props.ws.leftOccupied.value + OVERLAY_GAP}px)` }
	}
	// overlay: a fixed-width panel anchored to this pane's rail, leaving the canvas edge a small gap
	return props.side === "left"
		? { left: `${RAIL_WIDTH}px`, top: "0", bottom: "0", width, maxWidth: `calc(100% - ${RAIL_WIDTH + OVERLAY_GAP}px)` }
		: { right: `${RAIL_WIDTH}px`, top: "0", bottom: "0", width, maxWidth: `calc(100% - ${RAIL_WIDTH + OVERLAY_GAP}px)` }
})
</script>

<style scoped lang="scss">
.rb-pane {
	display: flex;
	min-height: 0;
	min-width: 0;
	background: var(--rb-pane);
}

/* docked */
.rb-pane-docked {
	position: relative;
	flex-shrink: 0;
	flex-direction: row;
	&.rb-pane-docked-left { border-right: 1px solid var(--rb-hair); }
	&.rb-pane-docked-right { border-left: 1px solid var(--rb-hair); }
	.rb-pane-inner { flex: 1; min-width: 0; display: flex; flex-direction: column; overflow-y: auto; }
}

/* rail */
.rb-rail {
	flex-shrink: 0;
	width: 40px;
	flex-direction: column;
	align-items: center;
	gap: 6px;
	padding-top: 10px;
	background: var(--rb-pane);
	&.rb-rail-left { border-right: 1px solid var(--rb-hair); }
	&.rb-rail-right { border-left: 1px solid var(--rb-hair); }
	.rb-rail-icon {
		width: 28px; height: 28px; display: flex; align-items: center; justify-content: center; border: none;
		border-radius: var(--rb-r); background: transparent; color: var(--rb-fg-2); cursor: pointer;
		&:hover { background: var(--rb-fill); color: var(--rb-ink-primary); }
		&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
	}
	.rb-rail-label {
		border: none; background: transparent; color: var(--rb-fg-2); cursor: pointer; padding: 4px 0;
		font-size: 12px; font-weight: 600;
		span { writing-mode: vertical-rl; }
		&:hover { color: var(--primary-color); }
	}
}

/* floating overlay / sheet / maximized */
.rb-pane-float {
	position: absolute;
	z-index: 20;
	flex-direction: column;
	border: 1px solid var(--rb-line);
	box-shadow: var(--rb-ov-shadow);
	&.st-overlay.side-left { border-radius: 0 var(--rb-r) var(--rb-r) 0; }
	&.st-overlay.side-right { border-radius: var(--rb-r) 0 0 var(--rb-r); }
	.rb-float-bar {
		display: flex; align-items: center; gap: 7px; flex-shrink: 0; padding: 8px 10px;
		border-bottom: 1px solid var(--rb-hair); font: 600 12px/1.3 var(--rb-disp); color: var(--rb-fg-2);
		.rb-float-name { flex: 1; min-width: 0; overflow-wrap: anywhere; }
		.rb-float-close {
			border: none; background: transparent; color: var(--rb-fg-2); cursor: pointer; padding: 2px;
			&:hover { color: var(--primary-color); }
		}
	}
	.rb-pane-inner { flex: 1; min-width: 0; display: flex; flex-direction: column; overflow-y: auto; }
}
</style>
