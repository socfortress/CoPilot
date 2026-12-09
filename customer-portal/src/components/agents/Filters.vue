<template>
	<div
		class="grid grid-cols-1 items-center gap-x-6 gap-y-4 @xl:grid-cols-2 @4xl:grid-cols-[repeat(4,minmax(0,1fr))_auto]"
	>
		<div>
			<n-select
				v-model:value="filters.status"
				data-testid="agents-status"
				:options="statusOptions"
				:placeholder="$t('common.fields.status')"
				:consistent-menu-width="false"
				clearable
			/>
		</div>
		<div>
			<n-select
				v-model:value="filters.os"
				:options="osOptions"
				:placeholder="$t('agents.filters.os')"
				:consistent-menu-width="false"
				clearable
			/>
		</div>
		<div>
			<n-select
				v-model:value="filters.criticality"
				data-testid="agents-criticality"
				multiple
				:options="criticalityChoices"
				:render-label="renderCriticalityLabel"
				:placeholder="$t('agents.criticality.label')"
				:consistent-menu-width="false"
				max-tag-count="responsive"
				clearable
			/>
		</div>
		<div>
			<n-input
				v-model:value="filters.search"
				:placeholder="$t('agents.filters.search')"
				clearable
				data-testid="agents-search"
			/>
		</div>
		<div class="flex items-center justify-between gap-2">
			<n-checkbox v-model:checked="filters.critical">{{ $t("agents.filters.critical") }}</n-checkbox>
			<n-button size="small" secondary @click="resetFilters">{{ $t("agents.filters.reset") }}</n-button>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { CriticalityChoice } from "./criticality"
import type { AgentStatus } from "@/types/agents"
import { NButton, NCheckbox, NInput, NSelect } from "naive-ui"
import { computed } from "vue"
import { agentStatusLabel } from "./agentStats"
import { criticalityOptions, renderCriticalityLabel } from "./criticality"

export interface AgentsFilters {
	status: AgentStatus | null
	critical: boolean
	/** Any of these criticalities (#1410); `not_set` is the agents with none. Empty: every agent. */
	criticality: CriticalityChoice[]
	os: string | null
	search: string | null
}

const props = defineProps<{
	status: AgentStatus[]
	os: string[]
}>()

const filters = defineModel<AgentsFilters>("value", { required: true })

const statusOptions = computed(() => {
	return props.status.map(status => ({ label: agentStatusLabel(status), value: status }))
})

const criticalityChoices = computed(() => criticalityOptions())

const osOptions = computed(() => {
	return props.os.map(os => ({ label: os, value: os }))
})

function resetFilters() {
	filters.value = {
		status: null,
		critical: false,
		criticality: [],
		os: null,
		search: null
	}
}
</script>
