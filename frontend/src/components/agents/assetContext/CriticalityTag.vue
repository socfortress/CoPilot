<template>
	<span
		class="criticality-tag inline-flex items-center gap-1.5 whitespace-nowrap"
		:class="size === 'medium' ? 'text-sm' : 'text-xs'"
		:data-criticality="level ?? NOT_SET"
		data-testid="criticality-tag"
	>
		<span v-if="tone" class="size-2 shrink-0 rounded-full" :style="{ backgroundColor: tone }" />
		<span v-else class="not-set-ring size-2 shrink-0 rounded-full" />
		<span :class="level ? 'text-default' : 'text-secondary'">{{ label }}</span>
	</span>
</template>

<script setup lang="ts">
// An agent's criticality as a dot and a word (#1410), the way SeverityTag shows an alert's severity.
// Not set is a hollow ring: nobody has assessed the asset, which isn't Low.
import type { AssetCriticality } from "@/types/agents"
import { computed } from "vue"
import { criticalityLabel, criticalityTone, normalizeCriticality, NOT_SET } from "./criticality"

const {
	criticality,
	count,
	size = "small"
} = defineProps<{
	criticality: AssetCriticality | null | undefined
	/** How many agents have it: "2 Critical". */
	count?: number
	size?: "small" | "medium"
}>()

const level = computed(() => normalizeCriticality(criticality))
const tone = computed(() => criticalityTone(criticality))
const label = computed(() =>
	count === undefined ? criticalityLabel(criticality) : `${count.toLocaleString()} ${criticalityLabel(criticality)}`
)
</script>

<style lang="scss" scoped>
.not-set-ring {
	border: 1.5px solid var(--fg-secondary-color);
}
</style>
