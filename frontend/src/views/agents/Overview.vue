<template>
	<div class="page">
		<DetailPageHeader :back-route="routeAgent()">
			<template #actions>
				<n-button v-if="agent" text size="small" :focusable="false" @click.stop="handleDelete">
					<template #icon>
						<Icon :name="DeleteIcon" :size="16" />
					</template>
					Delete Agent
				</n-button>
			</template>
		</DetailPageHeader>

		<CardEntity class="my-4" :highlighted="agent?.criticality === 'Critical'" :loading="loadingAgent">
			<template #headerMain>
				<div v-if="agent" class="text-default text-xl font-bold">
					{{ agent.hostname }}
				</div>
			</template>
			<template #headerExtra>
				<div class="flex items-center gap-2">
					<n-tag :type="isOnline ? 'success' : 'default'" round class="rounded-lg!" :bordered="false">
						{{ isOnline ? "ONLINE" : "OFFLINE" }}
					</n-tag>

					<CriticalitySelect
						v-if="agent"
						:agent-id="agent.agent_id"
						:customer-code="agent.customer_code"
						:criticality="agent.criticality"
						:rule="criticalityRule"
						@updated="onCriticality"
					/>

					<n-tag v-if="agent?.quarantined" type="warning" round class="rounded-lg!" :bordered="false">
						Quarantined
					</n-tag>

					<n-button size="small" :loading="upgradingAgent" @click="upgradeWazuhAgent()">
						Upgrade Wazuh Agent
					</n-button>
				</div>
			</template>
		</CardEntity>

		<n-card content-class="p-4! pt-1!">
			<n-spin :show="loadingAgent">
				<n-tabs type="line" animated default-value="Overview" pane-wrapper-class="min-h-100">
					<n-tab-pane name="Overview" tab="Overview" display-directive="show">
						<div v-if="agent" class="flex flex-col gap-4">
							<AssetContextCard :agent :rule="criticalityRule" @criticality="onCriticality" />
							<AgentExposureCard :agent />
							<OverviewSection :agent @updated="getAgent()" />
						</div>
					</n-tab-pane>
					<n-tab-pane name="Vulnerabilities" tab="Vulnerabilities" display-directive="show:lazy">
						<VulnerabilitiesGrid v-if="agent" :agent />
					</n-tab-pane>
					<n-tab-pane name="SCA" tab="SCA" display-directive="show:lazy">
						<ScaTable v-if="agent" :agent />
					</n-tab-pane>
					<n-tab-pane name="Cases" tab="Cases" display-directive="show:lazy">
						<!--
							<AgentCases v-if="agent" :agent />
						-->
						<CasesList v-if="agent" :preset="{ type: 'hostname', value: agent.hostname }" hide-filters />
					</n-tab-pane>
					<n-tab-pane name="Artifacts" tab="Artifacts" display-directive="show:lazy">
						<AgentFlowList v-if="agent" :agent />
					</n-tab-pane>
					<n-tab-pane name="Alerts" tab="Alerts" display-directive="show:lazy">
						<!--
							<AlertsList v-if="agent" :agent-hostname="agent.hostname" />
						-->
						<AlertsList
							v-if="agent"
							:preset="[{ type: 'assetName', value: agent.hostname }]"
							:show-filters="false"
						/>
					</n-tab-pane>
					<n-tab-pane name="collect" tab="Collect" display-directive="show:lazy">
						<ArtifactsCollect
							v-if="agent"
							:agent
							:hostname="agent.hostname"
							:artifacts
							hide-hostname-field
							@loaded-artifacts="artifacts = $event"
						/>
					</n-tab-pane>
					<n-tab-pane v-if="canRespond" name="command" tab="Command" display-directive="show:lazy">
						<ArtifactsCommand
							v-if="agent"
							:hostname="agent.hostname"
							:artifacts
							hide-hostname-field
							@loaded-artifacts="artifacts = $event"
						/>
					</n-tab-pane>
					<n-tab-pane v-if="canRespond" name="quarantine" tab="Quarantine" display-directive="show:lazy">
						<ArtifactsQuarantine
							v-if="agent"
							:hostname="agent.hostname"
							:artifacts
							hide-hostname-field
							@action-performed="getAgent()"
							@loaded-artifacts="artifacts = $event"
						/>
					</n-tab-pane>
					<n-tab-pane name="active-response" tab="Active Response" display-directive="show:lazy">
						<ActiveResponseAgent v-if="agent" :agent embedded />
					</n-tab-pane>
					<n-tab-pane name="file-collection" tab="File Collection" display-directive="show:lazy">
						<div class="section">
							<FileCollectionForm v-if="agent" :agent />
						</div>
					</n-tab-pane>
					<n-tab-pane name="data-store" tab="Data Store" display-directive="show:lazy">
						<div class="section">
							<AgentDataStore v-if="agent" :agent />
						</div>
					</n-tab-pane>
				</n-tabs>
			</n-spin>
		</n-card>
	</div>
</template>

<script setup lang="ts">
import type { Agent, CriticalityResult } from "@/types/agents"
import type { Artifact } from "@/types/artifacts"
import type { ApiError } from "@/types/common"
import { NButton, NCard, NSpin, NTabPane, NTabs, NTag, useDialog, useMessage } from "naive-ui"
import { computed, defineAsyncComponent, nextTick, onBeforeMount, ref } from "vue"
import { useRoute, useRouter } from "vue-router"
import Api from "@/api"
import CriticalitySelect from "@/components/agents/assetContext/CriticalitySelect.vue"
import { handleDeleteAgent } from "@/components/agents/utils"
import CardEntity from "@/components/common/cards/CardEntity.vue"
import DetailPageHeader from "@/components/common/DetailPageHeader.vue"
import Icon from "@/components/common/Icon.vue"
import { useNavigation } from "@/composables/useNavigation"
import { useAuthStore } from "@/stores/auth"
import { AgentStatus } from "@/types/agents"
import { getApiErrorMessage } from "@/utils"

const VulnerabilitiesGrid = defineAsyncComponent(
	() => import("@/components/agents/vulnerabilities/VulnerabilitiesGrid.vue")
)
const ScaTable = defineAsyncComponent(() => import("@/components/agents/sca/ScaTable.vue"))
// const AlertsList = defineAsyncComponent(() => import("@/components/alerts/AlertsList.vue"))
const AlertsList = defineAsyncComponent(() => import("@/components/incidentManagement/alerts/AlertsList.vue"))
const OverviewSection = defineAsyncComponent(() => import("@/components/agents/OverviewSection.vue"))
const AssetContextCard = defineAsyncComponent(() => import("@/components/agents/assetContext/AssetContextCard.vue"))
const AgentExposureCard = defineAsyncComponent(() => import("@/components/agents/AgentExposureCard.vue"))
// const AgentCases = defineAsyncComponent(() => import("@/components/agents/AgentCases.vue"))
const CasesList = defineAsyncComponent(() => import("@/components/incidentManagement/cases/CasesList.vue"))
const AgentFlowList = defineAsyncComponent(() => import("@/components/agents/agentFlow/AgentFlowList.vue"))
const ArtifactsCollect = defineAsyncComponent(() => import("@/components/artifacts/ArtifactsCollect.vue"))
const ArtifactsCommand = defineAsyncComponent(() => import("@/components/artifacts/ArtifactsCommand.vue"))
const ArtifactsQuarantine = defineAsyncComponent(() => import("@/components/artifacts/ArtifactsQuarantine.vue"))
const ActiveResponseAgent = defineAsyncComponent(() => import("@/components/activeResponse/ActiveResponseAgent.vue"))
const AgentDataStore = defineAsyncComponent(() => import("@/components/agents/dataStore/AgentDataStore.vue"))
const FileCollectionForm = defineAsyncComponent(
	() => import("@/components/agents/fileCollection/FileCollectionForm.vue")
)

const DeleteIcon = "ph:trash"

const { routeAgent } = useNavigation()
const message = useMessage()
const router = useRouter()
const dialog = useDialog()
const route = useRoute()
const loadingAgent = ref(false)
// Running a command or quarantining the host: admins and responders (#1219).
const canRespond = computed(() => useAuthStore().canRespond)
const upgradingAgent = ref(false)
const agent = ref<Agent | null>(null)
const agentId = ref<string | null>(null)
/** The rule that gave the agent its criticality (#1434); null when someone set it by hand. */
const criticalityRule = ref<string | null>(null)

const artifacts = ref<Artifact[]>([])

const isOnline = computed(() => {
	return agent.value?.wazuh_agent_status === AgentStatus.Active
})

function getAgent() {
	if (agentId.value) {
		loadingAgent.value = true

		Api.agents
			.getAgents({ agentId: agentId.value })
			.then(res => {
				if (res.data.success) {
					agent.value = res.data.agents[0] || null
				} else {
					message.error(res.data?.message || "An error occurred. Please try again later.")
					routeAgent().navigate()
				}
			})
			.catch(err => {
				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
				routeAgent().navigate()
			})
			.finally(() => {
				loadingAgent.value = false
			})
	}
}

function upgradeWazuhAgent() {
	if (agentId.value) {
		upgradingAgent.value = true

		Api.agents
			.upgradeWazuhAgent(agentId.value)
			.then(res => {
				if (res.data.success) {
					message.success(res.data?.message || "Agent upgraded successfully")
				} else {
					message.error(res.data?.message || "An error occurred. Please try again later.")
				}
			})
			.catch(err => {
				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
			})
			.finally(() => {
				upgradingAgent.value = false
			})
	}
}

function onCriticality(result: CriticalityResult) {
	if (agent.value) {
		agent.value.criticality = result.criticality
		agent.value.critical_asset = result.critical_asset
	}
	criticalityRule.value = result.criticality_rule
}

function handleDelete() {
	if (agent.value) {
		handleDeleteAgent({
			agent: agent.value,
			message,
			dialog,
			cbBefore: () => {
				loadingAgent.value = true
			},
			cbSuccess: () => {
				routeAgent().navigate()
			},
			cbAfter: () => {
				loadingAgent.value = false
			}
		})
	}
}

onBeforeMount(() => {
	if (route.params.id) {
		agentId.value = route.params.id.toString()

		nextTick(() => {
			getAgent()
		})
	} else {
		router.replace({ name: "Agents" }).catch(() => {})
	}
})
</script>
