<template>
	<div class="filter-row" :class="{ active, open: show }">
		<n-popover
			v-model:show="show"
			trigger="click"
			placement="bottom-start"
			to="body"
			:show-arrow="false"
			:style="{ padding: 0 }"
		>
			<template #trigger>
				<button type="button" class="filter-row-main" :aria-expanded="show" v-bind="$attrs">
					<span class="filter-row-label">{{ label }}</span>
					<span class="filter-row-value">
						<slot />
					</span>
					<span class="filter-row-chevron" aria-hidden="true">
						<Icon :name="show ? CloseIcon : OpenIcon" :size="12" />
					</span>
				</button>
			</template>
			<div class="filter-row-panel" :style="{ width: panelWidth }">
				<slot name="panel" :close />
			</div>
		</n-popover>
		<button
			v-if="active"
			type="button"
			class="filter-row-clear"
			:aria-label="`Clear ${label}`"
			:title="`Clear ${label}`"
			@click="emit('clear')"
		>
			<Icon :name="ClearIcon" :size="12" />
		</button>
	</div>
</template>

<script setup lang="ts">
// One filter of the Agents panel: its label, what it holds (grey when it filters nothing, white when it
// does) and a chevron. A click opens its picker below it; on a filter that is on, hovering swaps the
// chevron for a ✕ that clears it alone.
import { NPopover } from "naive-ui"
import { ref } from "vue"
import Icon from "@/components/common/Icon.vue"

defineOptions({ inheritAttrs: false })

const { label, active = false, panelWidth = "300px" } = defineProps<{
	label: string
	active?: boolean
	panelWidth?: string
}>()

const emit = defineEmits<{ (e: "clear"): void }>()

const OpenIcon = "carbon:chevron-down"
const CloseIcon = "carbon:chevron-up"
const ClearIcon = "carbon:close"

const show = ref(false)

function close() {
	show.value = false
}
</script>

<style lang="scss" scoped>
.filter-row {
	position: relative;

	.filter-row-main {
		all: unset;
		box-sizing: border-box;
		display: grid;
		grid-template-columns: 88px minmax(0, 1fr) 14px;
		align-items: center;
		gap: 8px;
		width: 100%;
		height: 28px;
		padding: 0 14px;
		font-size: 12px;
		color: var(--fg-secondary-color);
		cursor: pointer;
		transition: background-color 0.12s var(--bezier-ease);

		&:hover,
		&:focus-visible {
			background-color: var(--hover-color);
		}

		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: -2px;
		}
	}

	.filter-row-label {
		font-family: var(--font-family-mono);
		font-size: 10px;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--fg-secondary-color);
	}

	.filter-row-value {
		display: flex;
		align-items: center;
		gap: 6px;
		min-width: 0;
		white-space: nowrap;
		overflow: hidden;
	}

	.filter-row-chevron {
		display: inline-flex;
		color: var(--fg-tertiary-color);
	}

	.filter-row-clear {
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

	&:hover .filter-row-main,
	&.open .filter-row-main {
		background-color: var(--hover-color);

		.filter-row-label,
		.filter-row-chevron {
			color: var(--fg-default-color);
		}
	}

	&.active {
		.filter-row-label,
		.filter-row-value {
			color: var(--fg-default-color);
		}

		&:hover {
			.filter-row-chevron {
				visibility: hidden;
			}

			.filter-row-clear {
				display: inline-flex;
			}
		}
	}
}

.filter-row-panel {
	max-width: calc(100vw - 24px);
}
</style>
