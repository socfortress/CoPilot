<template>
	<n-tooltip :disabled="!reason" :style="{ maxWidth: '360px' }">
		<template #trigger>
			<span
				class="alert-priority-pill"
				:class="{ 'has-reason': !!reason }"
				:style="{ '--tone': priority ? PRIORITY_TONE[priority] : 'var(--border-color)' }"
				:data-testid="priority ? 'alert-priority-badge' : undefined"
				:tabindex="reason ? 0 : undefined"
			>
				<span v-if="priority" class="pill-priority" data-testid="priority-tag" :data-priority="priority">
					{{ priority }}
					<span
						v-if="changeLabel"
						class="inline-flex"
						role="img"
						:aria-label="changeLabel"
						data-testid="priority-change"
						:data-change="change"
					>
						<Icon :name="change === 'raised' ? RaisedIcon : LoweredIcon" :size="11" />
					</span>
				</span>
				<span v-if="severity" class="pill-severity" data-testid="alert-severity">
					<span class="size-1.5 shrink-0 rounded-full" :style="{ backgroundColor: SEVERITY_TONE[severity] }" />
					{{ severity }}
				</span>
			</span>
		</template>
		{{ reason }}
	</n-tooltip>
</template>

<script setup lang="ts">
// The alert's priority and the severity it started from, as one split pill (#1412): the priority on the
// left in its tone, with an arrow when an asset's criticality moved it, the severity on the right. The
// reason is in the tooltip. An older server sends no priority: then only the severity shows.
import type { AlertPriority, AlertPriorityChange, AlertSeverity } from "@/types/incidentManagement/alerts"
import { NTooltip } from "naive-ui"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { SEVERITY_TONE } from "@/components/socManagement/utils"
import { PRIORITY_TONE, priorityChangeLabel } from "../priority"

const { priority, change, severity, reason } = defineProps<{
	priority?: AlertPriority | null
	change?: AlertPriorityChange | null
	severity?: AlertSeverity | null
	reason?: string | null
}>()

const RaisedIcon = "carbon:arrow-up"
const LoweredIcon = "carbon:arrow-down"

const changeLabel = computed(() => priorityChangeLabel(change))
</script>

<style lang="scss" scoped>
.alert-priority-pill {
	display: inline-flex;
	align-items: stretch;
	height: 22px;
	overflow: hidden;
	border: 1px solid color-mix(in srgb, var(--tone) 40%, transparent);
	border-radius: var(--border-radius-small);
	font-family: var(--font-family-mono);
	font-size: 12px;
	line-height: 1;
	white-space: nowrap;

	&.has-reason {
		cursor: help;
	}

	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}

	.pill-priority {
		display: inline-flex;
		align-items: center;
		gap: 2px;
		padding: 0 7px;
		font-weight: 600;
		color: var(--tone);
		background-color: color-mix(in srgb, var(--tone) 12%, transparent);
	}

	.pill-severity {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: 0 7px;
		color: var(--fg-default-color);
	}

	.pill-priority + .pill-severity {
		border-left: 1px solid color-mix(in srgb, var(--tone) 40%, transparent);
	}
}
</style>
