<template>
	<n-tooltip to="body" :disabled="explained" :style="{ maxWidth: '400px' }">
		<template #trigger>
			<n-tag :size :bordered="false" data-testid="automatic-tag">
				<template #icon>
					<Icon :name="AutomaticIcon" :size="12" aria-label="Automatic tag" />
				</template>
				{{ tagText(tag) }}
				<template v-if="tag.missing_days">· not found now</template>
			</n-tag>
		</template>
		<span class="text-sm break-words">{{ tag.evidence }}</span>
	</n-tooltip>
</template>

<script setup lang="ts">
// A tag CoPilot added for software it found on an agent (#1434), told from the tags people add by its icon.
// What it's based on is in the tooltip.
import type { AutomaticTag } from "@/types/agents"
import { NTag, NTooltip } from "naive-ui"
import Icon from "@/components/common/Icon.vue"
import { tagText } from "./assetContext"

const {
	tag,
	size = "small",
	explained
} = defineProps<{
	tag: AutomaticTag
	size?: "tiny" | "small"
	/** The evidence is shown beside the tag already. */
	explained?: boolean
}>()

const AutomaticIcon = "carbon:radar"
</script>
