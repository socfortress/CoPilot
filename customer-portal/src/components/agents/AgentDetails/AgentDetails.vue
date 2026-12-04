<template>
	<n-spin :show="loadingDetails">
		<div class="@container min-h-50">
			<n-alert v-if="detailsError" :title="$t('agents.agentDetails.error')" type="error" :description="detailsError" />
			<!-- What the backend already served to customers, now in tabs (#1256); each loads when first opened. -->
			<n-tabs v-else-if="agent" v-model:value="activeTab" type="line" animated data-testid="agent-tabs">
				<n-tab-pane name="overview" :tab="$t('agents.agentDetails.tabs.overview')">
					<AgentOverview :agent @critical-asset-updated="handleCriticalAssetUpdated" />
				</n-tab-pane>
				<n-tab-pane
					name="vulnerabilities"
					:tab="$t('agents.agentDetails.tabs.vulnerabilities')"
					display-directive="show:lazy"
				>
					<AgentVulnerabilities :agent-id="agent.agent_id" :agent-label="agent.hostname" :initial-search />
				</n-tab-pane>
				<n-tab-pane name="sca" tab="SCA" display-directive="show:lazy">
					<AgentSca :agent-id="agent.agent_id" :agent-label="agent.hostname" :initial-policy />
				</n-tab-pane>
				<n-tab-pane name="cases" :tab="$t('agents.agentDetails.tabs.cases')" display-directive="show:lazy">
					<AgentCases :hostname="agent.hostname" />
				</n-tab-pane>
			</n-tabs>
		</div>
	</n-spin>
</template>

<script setup lang="ts">
import type { AgentCriticalUpdateSuccessPayload } from "../AgentCriticalSelect.vue"
import type { Agent } from "@/types/agents"
import type { ApiError } from "@/types/common"
import { NAlert, NSpin, NTabPane, NTabs } from "naive-ui"
import { ref, watch } from "vue"
import { useI18n } from "vue-i18n"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"
import AgentCases from "./AgentCases.vue"
import AgentOverview from "./AgentOverview.vue"
import AgentSca from "./AgentSca.vue"
import AgentVulnerabilities from "./AgentVulnerabilities.vue"

const props = defineProps<{
	agentId: string | number | null
	/** Opens this tab first: `vulnerabilities`, `sca` or `cases` (the Exposure page links them, #1289). */
	initialTab?: string
	/** The Vulnerabilities tab's search, prefilled. */
	initialSearch?: string
	/** The SCA policy to open. */
	initialPolicy?: string
}>()

const emit = defineEmits<{
	(e: "criticalAssetUpdated", value: AgentCriticalUpdateSuccessPayload): void
}>()
const { t } = useI18n()
const TABS = ["overview", "vulnerabilities", "sca", "cases"]
const firstTab = () => (props.initialTab && TABS.includes(props.initialTab) ? props.initialTab : "overview")

const agent = ref<Agent | null>(null)
const activeTab = ref(firstTab())
const detailsError = ref<string | null>(null)
const loadingDetails = ref(false)

async function loadAgentDetails() {
	if (props.agentId === null) return

	loadingDetails.value = true
	detailsError.value = null

	try {
		const response = await Api.agents.getAgentById(props.agentId.toString())
		agent.value = response.data.agents?.[0] || null
		if (!agent.value) {
			detailsError.value = t("agents.agentDetails.notFound")
		}
	} catch (err) {
		detailsError.value = getApiErrorMessage(err as ApiError)
	} finally {
		loadingDetails.value = false
	}
}

function handleCriticalAssetUpdated(payload: AgentCriticalUpdateSuccessPayload) {
	if (!agent.value) return
	agent.value.criticality = payload.criticality
	agent.value.critical_asset = payload.critical
	emit("criticalAssetUpdated", payload)
}

watch(
	() => props.agentId,
	async newAgentId => {
		agent.value = null
		activeTab.value = firstTab()
		detailsError.value = null

		if (newAgentId !== null) {
			await loadAgentDetails()
		}
	},
	{ immediate: true }
)
</script>
