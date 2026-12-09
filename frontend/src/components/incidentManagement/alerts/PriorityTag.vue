<template>
	<span
		class="priority-tag inline-flex items-center gap-1.5 whitespace-nowrap"
		:class="size === 'medium' ? 'text-sm' : 'text-xs'"
		:data-priority="priority"
		data-testid="priority-tag"
	>
		<span class="size-2 shrink-0 rounded-full" :style="{ backgroundColor: PRIORITY_TONE[priority] }" />
		<span class="text-default font-semibold">{{ priority }}</span>
		<span
			v-if="changeLabel"
			class="text-secondary inline-flex items-center"
			role="img"
			:aria-label="changeLabel"
			:title="changeLabel"
			data-testid="priority-change"
			:data-change="change"
		>
			<Icon :name="change === 'raised' ? RaisedIcon : LoweredIcon" :size="12" />
		</span>
	</span>
</template>

<script setup lang="ts">
// An alert's priority as a dot, the word (P1 to P5) and, when an asset's criticality moved it a step, an
// arrow that says so in words too (#1412). The reason goes beside it where there is room, or in a tooltip.
import type { AlertPriority, AlertPriorityChange } from "@/types/incidentManagement/alerts"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { PRIORITY_TONE, priorityChangeLabel } from "./priority"

const {
	priority,
	change = null,
	size = "small"
} = defineProps<{
	priority: AlertPriority
	change?: AlertPriorityChange | null
	size?: "small" | "medium"
}>()

const RaisedIcon = "carbon:arrow-up"
const LoweredIcon = "carbon:arrow-down"

const changeLabel = computed(() => priorityChangeLabel(change))
</script>
