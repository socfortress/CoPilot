<template>
	<n-popselect
		:value="selected"
		:options="CRITICALITY_FILTER_OPTIONS"
		:render-label
		:disabled="loading || disabled"
		size="medium"
		to="body"
		@update:value="update"
	>
		<slot :loading>
			<n-button
				:size
				secondary
				:loading
				:disabled
				class="criticality-select"
				data-testid="criticality-select"
				:aria-label="`Criticality: ${criticalityLabel(criticality)}. Change it`"
			>
				<CriticalityTag :criticality />
				<Icon :name="EditIcon" :size="12" class="ml-1.5 opacity-70" />
			</n-button>
		</slot>
	</n-popselect>
</template>

<script setup lang="ts">
// Sets an agent's criticality (#1410), Not set included: the dot-and-word levels in a popselect, as a
// case's severity is picked. Not set hands the agent to the criticality rules (#1434), so the level that
// comes back can be a rule's. Admins and analysts here; the portal has its own.
import type { SelectOption } from "naive-ui"
import type { AssetCriticality, CriticalityResult } from "@/types/agents"
import type { ApiError } from "@/types/common"
import { NButton, NPopselect, useMessage } from "naive-ui"
import { computed, h, shallowRef } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"
import { CRITICALITY_FILTER_OPTIONS, criticalityLabel, normalizeCriticality, NOT_SET } from "./criticality"
import CriticalityTag from "./CriticalityTag.vue"

const {
	agentId,
	customerCode,
	criticality,
	rule,
	disabled,
	size = "small"
} = defineProps<{
	agentId: string
	/** The agent's customer: picks it where two customers' agents share the id. */
	customerCode?: string | null
	criticality: AssetCriticality | null | undefined
	/** The rule that gave it. Picking the same level then sets it by hand. */
	rule?: string | null
	disabled?: boolean
	size?: "tiny" | "small"
}>()

const emit = defineEmits<{
	(e: "updated", value: CriticalityResult): void
}>()

const EditIcon = "uil:edit-alt"

const message = useMessage()
const loading = shallowRef(false)
const selected = computed(() => normalizeCriticality(criticality) ?? NOT_SET)

function renderLabel(option: SelectOption) {
	return h(CriticalityTag, {
		criticality: option.value === NOT_SET ? null : (option.value as AssetCriticality),
		size: "medium"
	})
}

async function update(value: string) {
	const level = value === NOT_SET ? null : normalizeCriticality(value)
	const same = level === normalizeCriticality(criticality)
	if (same && !(level && rule)) return

	loading.value = true
	try {
		const { data } = await Api.agents.setCriticality(agentId, level, customerCode)
		if (data.success) {
			emit("updated", {
				agent_id: data.agent_id,
				criticality: data.criticality,
				critical_asset: data.critical_asset,
				criticality_rule: data.criticality_rule
			})
			if (data.criticality !== level) {
				const by = data.criticality_rule ? `The rule “${data.criticality_rule}”` : "A rule"
				message.info(`${by} sets this agent to ${data.criticality}`, { duration: 6000 })
			} else if (same) {
				message.success(`${level} is now set by hand`)
			} else {
				message.success(level ? `Criticality set to ${level}` : "Criticality is Not set")
			}
		} else {
			message.warning(data.message || "Couldn't change the criticality")
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't change the criticality")
	} finally {
		loading.value = false
	}
}
</script>
