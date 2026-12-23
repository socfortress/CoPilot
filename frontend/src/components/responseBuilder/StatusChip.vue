<template>
	<span class="rb-status-chip" :class="`tone-${view.tone}`">
		<Icon :name="view.icon" :size="12" />
		<span>{{ view.word }}</span>
	</span>
</template>

<script setup lang="ts">
// DE-9: a status as an icon plus a word in its tone (section 7.4: never a colour alone), the one chip every surface
// showing a run's or a block's status uses. The view comes from blockView (runStatusView, resultStatusView).
import type { StatusView } from "./blockView"
import Icon from "@/components/common/Icon.vue"

defineProps<{ view: StatusView }>()
</script>

<style scoped lang="scss">
.rb-status-chip {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	min-height: 20px;
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	overflow-wrap: anywhere;
	font-size: 11px;
	font-weight: 500;
	line-height: 1.3;
	color: var(--rb-fg-2);
	background: var(--rb-fill);
	:deep(svg) {
		flex-shrink: 0;
	}
	&.tone-primary {
		color: var(--rb-ink-primary);
		background: color-mix(in srgb, var(--primary-color) 14%, transparent);
	}
	&.tone-success {
		color: var(--rb-ink-success);
		background: color-mix(in srgb, var(--success-color) 14%, transparent);
	}
	&.tone-warning {
		color: var(--rb-ink-warning);
		background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	}
	&.tone-error {
		color: var(--rb-ink-error);
		background: color-mix(in srgb, var(--error-color) 14%, transparent);
	}
	&.tone-info {
		color: var(--rb-ink-info);
		background: color-mix(in srgb, var(--info-color) 14%, transparent);
	}
	&.tone-muted {
		color: var(--rb-fg-2);
		background: var(--rb-fill);
	}
}
</style>
