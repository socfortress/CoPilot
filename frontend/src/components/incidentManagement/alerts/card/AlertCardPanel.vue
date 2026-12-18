<template>
	<div class="alert-card-panel" :style="{ width }">
		<div class="panel-header">
			<span>{{ title }}</span>
			<span v-if="count !== undefined" class="panel-count">{{ count }}</span>
		</div>
		<div v-if="$slots.search" class="panel-search">
			<slot name="search" />
		</div>
		<n-scrollbar class="panel-body" :style="{ maxHeight }">
			<slot />
		</n-scrollbar>
		<div v-if="$slots.footer" class="panel-footer">
			<slot name="footer" />
		</div>
	</div>
</template>

<script setup lang="ts">
// The list a relation cell of the alert card opens (customer, assets, cases): a header naming it, an
// optional search, the rows (`.panel-row`), scrolling past `maxHeight`.
import { NScrollbar } from "naive-ui"

const {
	title,
	count,
	width = "340px",
	maxHeight = "320px"
} = defineProps<{
	title: string
	count?: number
	width?: string
	maxHeight?: string
}>()
</script>

<style lang="scss" scoped>
.alert-card-panel {
	max-width: calc(100vw - 24px);

	.panel-header {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 10px 14px;
		border-bottom: 1px solid var(--border-color);
		font-family: var(--font-family-mono);
		font-size: 10.5px;
		line-height: 1;
		letter-spacing: 0.1em;
		text-transform: uppercase;
		color: var(--fg-secondary-color);

		.panel-count {
			color: var(--fg-default-color);
		}
	}

	.panel-search {
		padding: 10px 14px;
	}

	.panel-footer {
		padding: 8px 10px 8px 8px;
		border-top: 1px solid var(--border-color);
		background-color: var(--bg-body-color);
	}

	:deep(.panel-row) {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: 8px;
		padding: 6px 10px 6px 14px;
		border-top: 1px solid var(--border-color);

		&:first-child {
			border-top: none;
		}

		&:hover {
			background-color: var(--hover-color);
		}
	}

	:deep(.panel-row-name) {
		display: flex;
		align-items: center;
		gap: 8px;
		min-width: 0;
		font-size: 12.5px;

		> .truncate {
			min-width: 0;
		}
	}

	:deep(.panel-empty) {
		padding: 12px 14px;
		font-size: 12.5px;
		color: var(--fg-secondary-color);
	}
}
</style>
