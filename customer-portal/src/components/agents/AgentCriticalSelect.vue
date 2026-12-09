<template>
	<n-select
		to="body"
		:value="selected"
		:options
		:render-label="renderCriticalityLabel"
		:loading
		size="small"
		class="min-w-36"
		:disabled="readOnly"
		:title="readOnly ? $t('common.readOnly.hint') : undefined"
		:consistent-menu-width="false"
		data-testid="agent-criticality"
		@update:value="handleChange"
	/>
</template>

<script setup lang="ts">
import type { CriticalityChoice } from "./criticality"
import type { AgentCriticality } from "@/types/agents"
import type { ApiError } from "@/types/common"
import { NSelect, useMessage } from "naive-ui"
import { computed, ref, watch } from "vue"
import { useI18n } from "vue-i18n"
import Api from "@/api"
import { useReadOnly } from "@/composables/common/useReadOnly"
import { getApiErrorMessage } from "@/utils"
import {
	criticalityChoice,
	criticalityLabel,
	criticalityOptions,
	criticalityValue,
	normalizeCriticality,
	renderCriticalityLabel
} from "./criticality"

/** The level saved, and `critical` (Critical only) for the cards that still count critical assets. */
export interface AgentCriticalUpdateSuccessPayload {
	agentId: string | number
	criticality: AgentCriticality | null
	critical: boolean
}

/** The level kept after a refused change. */
export interface AgentCriticalUpdateErrorPayload {
	agentId: string | number
	criticality: AgentCriticality | null
	critical: boolean
	message: string
}

const props = defineProps<{
	agentId: string | number
	/** Low to Critical, or null for Not set (#1410). */
	criticality: string | null | undefined
	/** Its customer: read-only there, the select is disabled (#1312). */
	customerCode?: string | null
}>()

const emit = defineEmits<{
	success: [AgentCriticalUpdateSuccessPayload]
	error: [AgentCriticalUpdateErrorPayload]
}>()

const readOnly = useReadOnly(() => props.customerCode)

const message = useMessage()
const { t } = useI18n()

const options = computed(() => criticalityOptions())

const selected = ref<CriticalityChoice>(criticalityChoice(props.criticality))
const loading = ref(false)

watch(
	() => props.criticality,
	value => {
		selected.value = criticalityChoice(value)
	}
)

async function handleChange(value: CriticalityChoice) {
	if (loading.value || value === selected.value) return

	const previous = selected.value
	selected.value = value
	loading.value = true

	try {
		const wanted = criticalityValue(value)
		const { data } = await Api.agents.setAgentCriticality(props.agentId.toString(), wanted, props.customerCode)
		// The server's answer is what was saved: cleared, an agent can get its level from the SOC's rules (#1434).
		const saved = "criticality" in data ? normalizeCriticality(data.criticality) : wanted
		selected.value = criticalityChoice(saved)
		if (saved && !wanted) message.info(t("agents.criticality.setByRules", { level: criticalityLabel(saved) }))
		else if (saved) message.success(t("agents.criticality.updated", { level: criticalityLabel(saved) }))
		else message.success(t("agents.criticality.cleared"))
		emit("success", { agentId: props.agentId, criticality: saved, critical: saved === "Critical" })
	} catch (err) {
		selected.value = previous
		const text = getApiErrorMessage(err as ApiError)
		message.error(text)
		const kept = criticalityValue(previous)
		emit("error", { agentId: props.agentId, criticality: kept, critical: kept === "Critical", message: text })
	} finally {
		loading.value = false
	}
}
</script>
