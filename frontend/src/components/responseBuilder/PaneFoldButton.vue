<template>
	<button
		v-if="fold"
		type="button"
		class="rb-pane-fold"
		:class="`rb-pane-fold-${fold.side}`"
		:data-test="`pane-fold-${fold.side}`"
		:title="`Hide ${fold.label}`"
		:aria-label="`Hide ${fold.label}`"
		@click="fold.collapse()"
	>
		<Icon name="carbon:side-panel-close" :size="15" />
	</button>
</template>

<script setup lang="ts">
// A docked pane's fold control (DE-1), placed by each pane in its own header row: the last item of the Build
// pane's header, the first of the Data pane's. It renders nothing outside a docked ResizablePane.
import { computed, inject } from "vue"
import Icon from "@/components/common/Icon.vue"
import { PANE_FOLD_KEY } from "./paneFold"

const injected = inject(PANE_FOLD_KEY, null)
const fold = computed(() => injected?.value ?? null)
</script>

<style scoped lang="scss">
.rb-pane-fold {
	display: flex;
	align-items: center;
	justify-content: center;
	flex: none;
	width: 24px;
	height: 24px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg-2);
	cursor: pointer;
	&:hover {
		color: var(--primary-color);
		border-color: var(--primary-color);
	}
}
/* the Build pane's control sits at the far end of its header */
.rb-pane-fold-left {
	margin-left: auto;
}
</style>
