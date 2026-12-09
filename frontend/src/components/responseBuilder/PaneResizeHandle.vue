<template>
	<div
		class="rb-resize"
		:class="{ active: pane.resizing.value }"
		role="separator"
		aria-orientation="vertical"
		:aria-label="label"
		:aria-valuenow="pane.effectiveWidth.value"
		:aria-valuemin="pane.minWidth.value"
		:aria-valuemax="pane.maxWidth.value"
		tabindex="0"
		@pointerdown="pane.onResizeDown"
		@pointermove="pane.onResizeMove"
		@pointerup="pane.onResizeUp"
		@pointercancel="pane.onResizeUp"
		@keydown="pane.onResizeKey"
		@dblclick="pane.onResizeReset"
	/>
</template>

<script setup lang="ts">
// A pane's resize handle (usePaneWidth): dragged, keyed (←/→ by 16px, Home, End) or double-clicked to reset.
// The editor's two panes (through ResizablePane) and the Apps page's list use it.
import type { PaneWidthHandle } from "./usePaneWidth"

defineProps<{
	pane: PaneWidthHandle
	label: string
}>()
</script>

<style scoped lang="scss">
.rb-resize {
	flex: 0 0 6px;
	margin: 0 -3px;
	position: relative;
	z-index: 2;
	cursor: col-resize;
	touch-action: none;
	&::after {
		content: "";
		position: absolute;
		top: 0;
		bottom: 0;
		left: 2px;
		width: 2px;
		background: var(--rb-line);
		transition: background 0.12s;
	}
	&:hover::after,
	&:focus-visible::after,
	&.active::after {
		background: var(--primary-color);
	}
	&:focus-visible {
		outline: none;
	}
}
</style>
