<template>
	<div class="flex flex-col gap-1" data-testid="alert-asset-context-row">
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1.5">
			<a
				v-if="asset.agent_id"
				:href="routeAgent(asset.agent_id).href()"
				class="text-primary font-mono text-sm"
				@click="follow($event, asset.agent_id)"
			>
				{{ asset.hostname || asset.asset_name }}
				<Icon :name="LinkIcon" :size="12" class="relative top-0.5" />
			</a>
			<span v-else class="font-mono text-sm">{{ asset.asset_name }}</span>

			<template v-if="asset.agent_id">
				<CriticalityTag :criticality="asset.criticality" />
				<span v-if="asset.role" class="text-sm" data-testid="alert-asset-role">
					{{ asset.role }}
				</span>
				<n-tag
					v-for="tag of asset.tags"
					:key="tagText(tag)"
					size="tiny"
					:bordered="false"
					data-testid="alert-asset-tag"
				>
					{{ tagText(tag) }}
				</n-tag>
				<AutomaticTag v-for="tag of asset.automatic_tags" :key="`automatic ${tagText(tag)}`" :tag size="tiny" />
				<n-popover v-if="asset.notes" trigger="click" to="body" :style="{ maxWidth: '420px' }">
					<template #trigger>
						<n-button text size="tiny" type="primary">Notes</n-button>
					</template>
					<div class="text-sm whitespace-pre-wrap">{{ asset.notes }}</div>
				</n-popover>
			</template>
			<span v-else class="text-secondary text-xs">{{ matchNote(asset.match) }}</span>
			<n-tag
				v-if="priorityLabel && asset.decides_priority"
				size="tiny"
				:bordered="false"
				type="info"
				data-testid="alert-asset-decides-priority"
			>
				{{ priorityLabel }}
			</n-tag>
		</div>

		<div
			v-if="priorityLabel && asset.match_pending"
			class="text-secondary text-xs"
			data-testid="alert-asset-match-pending"
		>
			Found just now: the priority counts this agent once it's matched (within 10 minutes).
		</div>

		<div v-if="details" class="text-secondary text-xs">{{ details }}</div>
	</div>
</template>

<script setup lang="ts">
// One of an alert's assets: the agent behind it and what the SOC recorded about that agent (#1410), on the
// alert's Overview and in the asset's own pop-up.
import type { AlertAssetContext } from "@/types/agents"
import { NButton, NPopover, NTag } from "naive-ui"
import { computed } from "vue"
import { knowledgeRoleText, matchNote, tagText } from "@/components/agents/assetContext/assetContext"
import AutomaticTag from "@/components/agents/assetContext/AutomaticTag.vue"
import CriticalityTag from "@/components/agents/assetContext/CriticalityTag.vue"
import Icon from "@/components/common/Icon.vue"
import { useNavigation } from "@/composables/useNavigation"

const { asset, priorityLabel } = defineProps<{
	asset: AlertAssetContext
	/** What the deciding asset did to the alert's priority. Without it, the row leaves the priority out. */
	priorityLabel?: string
}>()

const LinkIcon = "carbon:launch"

const { routeAgent } = useNavigation()

const details = computed(() => {
	const parts = [
		asset.owner && `Owner: ${asset.owner}`,
		asset.business_unit && `Business unit: ${asset.business_unit}`
	]
	if (asset.services.length) parts.push(`Services: ${asset.services.join(", ")}`)
	if (asset.knowledge_roles.length) {
		parts.push(`Customer Knowledge: ${asset.knowledge_roles.map(knowledgeRoleText).join(", ")}`)
	}
	return parts.filter(Boolean).join(" · ")
})

function follow(event: MouseEvent, agentId: string) {
	// Leave a modified click (new tab / window) to the browser.
	if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
	event.preventDefault()
	routeAgent(agentId).navigate()
}
</script>
