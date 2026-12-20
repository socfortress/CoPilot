<template>
	<div class="criticality-row" :class="{ active: picked.length }" role="group" aria-label="Criticality filter">
		<span class="criticality-label">Criticality</span>
		<span class="criticality-bar">
			<n-tooltip v-for="segment of CRITICALITY_SEGMENTS" :key="segment.value" placement="top" :delay="150" :style="{ padding: '4px 8px' }">
				<template #trigger>
					<button
						type="button"
						class="criticality-segment"
						:class="{ on: picked.includes(segment.value) }"
						:aria-pressed="picked.includes(segment.value)"
						:aria-label="segment.label"
						:data-testid="`criticality-segment-${segment.value}`"
						@click="picked = toggleCriticality(picked, segment.value)"
					/>
				</template>
				<span class="text-xs">{{ segment.label }}</span>
			</n-tooltip>
		</span>
		<span class="criticality-summary" data-testid="criticality-summary">{{ criticalitySummary(picked) }}</span>
		<button
			v-if="picked.length"
			type="button"
			class="criticality-clear"
			aria-label="Clear Criticality"
			title="Clear Criticality"
			@click="picked = []"
		>
			<Icon :name="ClearIcon" :size="12" />
		</button>
	</div>
</template>

<script setup lang="ts">
// The Criticality filter as a bar of five segments (Critical, High, Medium, Low, Not set): a white segment
// is picked, several at once; the letters after it sum them up ("C·H·NS") in a column of fixed width, so
// picking more never squeezes the bar. Hover a segment for its name; hover the row while something is picked
// for a ✕ that clears it.
import type { CriticalityFilterValue } from "../assetContext/criticality"
import { NTooltip } from "naive-ui"
import Icon from "@/components/common/Icon.vue"
import { CRITICALITY_SEGMENTS, criticalitySummary, toggleCriticality } from "./toolbar"

const picked = defineModel<CriticalityFilterValue[]>({ default: () => [] })

const ClearIcon = "carbon:close"
</script>

<style lang="scss" scoped>
.criticality-row {
	position: relative;
	display: grid;
	grid-template-columns: 88px minmax(0, 1fr) 62px 14px;
	align-items: center;
	gap: 8px;
	height: 28px;
	padding: 0 14px;
	font-size: 12px;
	transition: background-color 0.12s var(--bezier-ease);

	&:hover {
		background-color: var(--hover-color);
	}

	.criticality-label {
		font-family: var(--font-family-mono);
		font-size: 10px;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--fg-secondary-color);
	}

	.criticality-bar {
		display: flex;
		align-items: center;
		gap: 3px;
		height: 14px;
	}

	.criticality-segment {
		all: unset;
		position: relative;
		flex: 1;
		height: 14px;
		cursor: pointer;

		&::before {
			content: "";
			position: absolute;
			inset: 4px 0;
			border-radius: 1px;
			background-color: var(--border-color);
			transition: background-color 0.12s var(--bezier-ease);
		}

		&:hover::before {
			background-color: var(--fg-tertiary-color);
		}

		&.on::before {
			background-color: var(--fg-default-color);
		}

		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 1px;
		}
	}

	.criticality-summary {
		font-family: var(--font-family-mono);
		font-size: 10px;
		text-align: right;
		white-space: nowrap;
		color: var(--fg-tertiary-color);
	}

	.criticality-clear {
		all: unset;
		position: absolute;
		top: 4px;
		right: 10px;
		display: none;
		align-items: center;
		justify-content: center;
		width: 20px;
		height: 20px;
		border-radius: var(--border-radius-small);
		color: var(--fg-default-color);
		cursor: pointer;

		&:hover {
			background-color: var(--border-color);
		}

		&:focus-visible {
			display: inline-flex;
			outline: 2px solid var(--primary-color);
		}
	}

	&.active {
		.criticality-label,
		.criticality-summary {
			color: var(--fg-default-color);
		}

		&:hover .criticality-clear {
			display: inline-flex;
		}
	}
}
</style>
