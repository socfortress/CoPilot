<template>
	<n-virtual-list
		:items
		:item-size="ROW_HEIGHT"
		:style="{ maxHeight: `${ROW_HEIGHT * 5.5}px` }"
		class="border-default rounded-lg border"
		data-testid="selected-agents"
	>
		<template #default="{ item }">
			<div
				:key="item.key"
				class="flex items-center gap-3 px-3 text-sm"
				:style="{ height: `${ROW_HEIGHT}px` }"
				data-testid="selected-agent"
			>
				<span class="text-default max-w-1/2 shrink-0 truncate" :title="item.agent.hostname">
					<bdi>{{ item.agent.hostname }}</bdi>
					({{ item.agent.agent_id }})
				</span>
				<span class="text-secondary min-w-0 grow truncate text-xs" :title="item.agent.os">
					<bdi>{{ item.agent.os }}</bdi>
				</span>
				<CriticalityTag :criticality="item.agent.criticality" class="shrink-0" />
				<span class="text-secondary shrink-0 font-mono text-xs">{{ item.agent.customer_code }}</span>
				<n-button
					text
					size="small"
					:aria-label="`Take ${item.agent.hostname} out of the selection`"
					@click="emit('remove', item.agent)"
				>
					<Icon :name="RemoveIcon" :size="16" />
				</n-button>
			</div>
		</template>
	</n-virtual-list>
</template>

<script setup lang="ts">
// The agents selected on the Agents page, for the dialogs that act on all of them. Only the rows in
// view are drawn: "Select all" can select thousands.
import type { Agent } from "@/types/agents"
import { NButton, NVirtualList } from "naive-ui"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { summaryKey } from "./assetContext/assetContext"
import CriticalityTag from "./assetContext/CriticalityTag.vue"

const { agents } = defineProps<{ agents: Agent[] }>()

const emit = defineEmits<{
	(e: "remove", value: Agent): void
}>()

const RemoveIcon = "carbon:close"
const ROW_HEIGHT = 32

const items = computed(() => agents.map(agent => ({ key: summaryKey(agent), agent })))
</script>
