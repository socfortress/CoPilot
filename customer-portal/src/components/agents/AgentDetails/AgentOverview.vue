<template>
	<div class="flex flex-col gap-4">
		<EntityDetailsCard :fields>
			<template #suffix>
				<CardKV label="wazuh_agent_status">
					<Chip
						v-bind="statusTagProps(agent.wazuh_agent_status)"
						:value="agentStatusLabel(agent.wazuh_agent_status).toUpperCase()"
					/>
				</CardKV>

				<CardKV label="criticality">
					<AgentCriticalSelect
						:agent-id="agent.agent_id"
						:customer-code="agent.customer_code"
						:criticality="agent.criticality"
						@success="handleCriticalAssetUpdateSuccess"
					/>
				</CardKV>
			</template>
		</EntityDetailsCard>

		<AgentAssetContext :agent-id="agent.agent_id" />
	</div>
</template>

<script setup lang="ts">
import type { AgentCriticalUpdateSuccessPayload } from "../AgentCriticalSelect.vue"
import type { Field } from "@/components/common/entity/EntityDetailsCard.vue"
import type { Agent } from "@/types/agents"
import _omit from "lodash/omit"
import { computed } from "vue"
import CardKV from "@/components/common/cards/CardKV.vue"
import Chip from "@/components/common/Chip.vue"
import EntityDetailsCard from "@/components/common/entity/EntityDetailsCard.vue"
import { statusTagProps } from "@/utils"
import AgentCriticalSelect from "../AgentCriticalSelect.vue"
import { agentStatusLabel } from "../agentStats"
import AgentAssetContext from "./AgentAssetContext.vue"

const props = defineProps<{
	agent: Agent
}>()

const emit = defineEmits<{
	(e: "criticalAssetUpdated", value: AgentCriticalUpdateSuccessPayload): void
}>()

const fields = computed<Field[]>(() =>
	// The status chip and the criticality select have cards of their own, after these
	// (critical_asset is the select's flag).
	Object.entries(_omit(props.agent, ["critical_asset", "criticality", "wazuh_agent_status"])).map(([key, value]) => ({
		label: key,
		value
	}))
)

function handleCriticalAssetUpdateSuccess(payload: AgentCriticalUpdateSuccessPayload) {
	emit("criticalAssetUpdated", payload)
}
</script>
