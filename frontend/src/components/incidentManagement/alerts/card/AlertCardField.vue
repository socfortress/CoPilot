<template>
	<component
		:is="interactive ? 'button' : 'div'"
		:type="interactive ? 'button' : undefined"
		class="alert-card-field"
		:class="{ interactive, open }"
		:aria-expanded="interactive ? open : undefined"
		:data-field="label.toLowerCase()"
	>
		<span class="field-label">
			<span>{{ label }}</span>
			<span class="field-extra">
				<n-spin v-if="loading" :size="10" />
				<slot v-else name="extra">
					<template v-if="extra !== undefined">{{ extra }}</template>
					<Icon v-else-if="interactive" :name="open ? CloseIcon : OpenIcon" :size="12" />
				</slot>
			</span>
		</span>
		<span class="field-value">
			<slot />
		</span>
	</component>
</template>

<script setup lang="ts">
// One cell of the alert card's field grid: its label on top, its value below. A cell that opens something
// (an editor, a list) is a button; one that doesn't is plain text. Its extra (top right) is a count or a
// caret that turns while the cell's menu is open.
import { NSpin } from "naive-ui"
import Icon from "@/components/common/Icon.vue"

const {
	label,
	extra,
	interactive = true,
	open = false,
	loading = false
} = defineProps<{
	label: string
	extra?: string | number
	interactive?: boolean
	open?: boolean
	loading?: boolean
}>()

const OpenIcon = "carbon:chevron-down"
const CloseIcon = "carbon:chevron-up"
</script>

<style lang="scss" scoped>
.alert-card-field {
	all: unset;
	box-sizing: border-box;
	display: flex;
	flex-direction: column;
	gap: 7px;
	min-width: 0;
	padding: 10px 14px;
	transition: background-color 0.15s var(--bezier-ease);

	.field-label {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 6px;
		font-family: var(--font-family-mono);
		font-size: 10px;
		line-height: 1;
		letter-spacing: 0.1em;
		text-transform: uppercase;
		color: var(--fg-secondary-color);
		transition: color 0.15s var(--bezier-ease);
	}

	.field-extra {
		display: inline-flex;
		align-items: center;
		color: var(--fg-tertiary-color);
		letter-spacing: 0;
	}

	.field-value {
		display: flex;
		align-items: center;
		gap: 6px;
		min-width: 0;
		min-height: 18px;
		font-size: 13px;
		white-space: nowrap;
	}

	&.interactive {
		cursor: pointer;

		&:hover,
		&.open {
			background-color: var(--hover-color);

			.field-label {
				color: var(--fg-default-color);
			}

			.field-extra {
				color: var(--primary-color);
			}
		}

		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: -2px;
		}
	}
}
</style>
