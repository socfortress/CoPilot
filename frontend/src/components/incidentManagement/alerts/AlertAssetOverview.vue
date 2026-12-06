<template>
	<div class="flex flex-col">
		<LicenseFeatureCheck
			feature="SOCFORTRESS AI"
			@response="
				(() => {
					licenseChecked = true
					licenseResponse = $event
				})()
			"
		/>

		<div v-if="resolvedAsset" :class="fullWidth ? 'pt-4' : 'px-6 pt-4'" data-testid="asset-agent">
			<AlertAssetContextRow v-if="assetContext" :asset="assetContext" />
			<div v-else class="text-secondary flex flex-wrap items-center gap-3 text-sm">
				<span>{{ contextFailure ?? noAgentText }}</span>
				<n-button v-if="contextFailure" size="tiny" @click="loadContext(resolvedAsset.alert_linked)">
					Try again
				</n-button>
			</div>
		</div>

		<n-spin
			:show="loadingDetails || !licenseChecked"
			content-class="flex flex-wrap gap-3"
			:class="fullWidth ? 'py-4' : 'px-6 py-4'"
			:size="18"
		>
			<AIVelociraptorArtifactRecommendationButton
				v-if="resolvedAsset && agentId"
				:index-id="resolvedAsset.index_id"
				:index-name="resolvedAsset.index_name"
				:agent-id
				:alert-id="resolvedAsset.alert_linked"
				:force-license-response="licenseResponse"
			/>
			<AIWazuhExclusionRuleButton
				v-if="resolvedAsset"
				:index-id="resolvedAsset.index_id"
				:index-name="resolvedAsset.index_name"
				:alert-id="resolvedAsset.alert_linked"
				:force-license-response="licenseResponse"
			/>
			<AIAnalystButton
				v-if="resolvedAsset"
				:index-id="resolvedAsset.index_id"
				:index-name="resolvedAsset.index_name"
				:alert-id="resolvedAsset.alert_linked"
				:force-license-response="licenseResponse"
			/>
		</n-spin>

		<n-divider class="my-0!" />

		<n-tabs type="line" animated :tabs-padding="fullWidth ? 0 : 24">
			<n-tab-pane name="Info" tab="Info" display-directive="show">
				<div v-if="alertContext" :class="fullWidth ? 'pt-3' : 'p-6 pt-3'">
					<AlertAssetInfo v-if="resolvedAsset" :asset="resolvedAsset" />
				</div>
			</n-tab-pane>
			<n-tab-pane name="Context" tab="Context" display-directive="show">
				<n-spin :show="loadingContext" class="min-h-40">
					<div v-if="alertContext" :class="fullWidth ? 'pt-3' : 'p-6 pt-3'">
						<div class="mb-4 flex flex-wrap gap-3">
							<Badge type="splitted">
								<template #label>id</template>
								<template #value>#{{ alertContext.id }}</template>
							</Badge>
							<Badge type="splitted">
								<template #label>source</template>
								<template #value>
									{{ alertContext.source }}
								</template>
							</Badge>
						</div>

						<CodeSource :code="alertContext.context" lang="json" />
					</div>
				</n-spin>
			</n-tab-pane>
			<n-tab-pane
				v-if="isInvestigationAvailable"
				name="Investigate"
				tab="Investigate"
				display-directive="show:lazy"
			>
				<div :class="fullWidth ? 'pt-3' : 'p-6 pt-3'">
					<div class="flex flex-wrap gap-2">
						<ThreatIntelProcessEvaluationProvider
							v-for="pn of processNameList"
							:key="pn"
							v-slot="{ openEvaluation }"
							:process-name="pn"
						>
							<n-card
								size="small"
								embedded
								class="hover:border-primary cursor-pointer overflow-hidden"
								@click="openEvaluation()"
							>
								{{ pn }}
							</n-card>
						</ThreatIntelProcessEvaluationProvider>
					</div>
				</div>
			</n-tab-pane>
			<n-tab-pane
				v-if="isWazuhSource"
				name="CoPilot Searches"
				tab="CoPilot Searches"
				display-directive="show:lazy"
			>
				<div :class="fullWidth ? 'pt-3' : 'p-6 pt-3'">
					<AlertAssetSearches v-if="resolvedAsset" :asset="resolvedAsset" />
				</div>
			</n-tab-pane>
			<n-tab-pane
				v-if="isWazuhSource"
				name="Artifact Collection"
				tab="Artifact Collection"
				display-directive="show:lazy"
			>
				<div :class="fullWidth ? 'pt-2' : 'p-7 pt-2'">
					<ArtifactsCollect
						v-if="agent"
						:agent
						:hostname="agent.hostname"
						:artifacts-filter="{ hostname: agent.hostname }"
						hide-hostname-field
						velociraptor-id="string"
						hide-velociraptor-id-field
					/>
					<n-empty v-else :description="noAgentText" class="h-40 justify-center text-center" />
				</div>
			</n-tab-pane>
			<n-tab-pane v-if="isWazuhSource" name="Alert Timeline" tab="Alert Timeline" display-directive="show:lazy">
				<div :class="fullWidth ? 'pt-2' : 'p-7 pt-2'">
					<AlertDetailTimeline v-if="resolvedAsset" :asset="resolvedAsset" />
				</div>
			</n-tab-pane>
			<n-tab-pane v-if="isWazuhSource" name="File Collection" tab="File Collection" display-directive="show:lazy">
				<div :class="fullWidth ? 'pt-2' : 'p-7 pt-2'">
					<FileCollectionForm v-if="agent" :agent />
					<n-empty v-else :description="noAgentText" class="h-40 justify-center text-center" />
				</div>
			</n-tab-pane>
			<n-tab-pane v-if="isWazuhSource" name="Data Store" tab="Data Store" display-directive="show:lazy">
				<div :class="fullWidth ? 'pt-2' : 'p-7 pt-2'">
					<AgentDataStore v-if="agent" :agent />
					<n-empty v-else :description="noAgentText" class="h-40 justify-center text-center" />
				</div>
			</n-tab-pane>
		</n-tabs>
	</div>
</template>

<script setup lang="ts">
import type { AgentRef } from "@/types/agents"
import type { ApiError } from "@/types/common"
import type { AlertAsset, AlertContext } from "@/types/incidentManagement/alerts"
import { NButton, NCard, NDivider, NEmpty, NSpin, NTabPane, NTabs, useMessage } from "naive-ui"
import { computed, defineAsyncComponent, ref, watch } from "vue"
import Api from "@/api"
import Badge from "@/components/common/Badge.vue"
import { useEntityDetails } from "@/composables/useEntityDetails"
import { getApiErrorMessage } from "@/utils"
import AlertAssetContextRow from "./AlertAssetContextRow.vue"
import { useAlertAssetContext } from "./useAlertAssetContext"

const {
	asset,
	alertId,
	assetId,
	fullWidth = false
} = defineProps<{
	asset?: AlertAsset
	alertId?: number
	assetId?: number
	fullWidth?: boolean
}>()

const emit = defineEmits<{
	(e: "loaded", value: AlertAsset): void
}>()

const AlertAssetInfo = defineAsyncComponent(() => import("./AlertAssetInfo.vue"))
const AlertDetailTimeline = defineAsyncComponent(() => import("./AlertDetailTimeline.vue"))
const AlertAssetSearches = defineAsyncComponent(() => import("@/components/copilotSearches/AlertAssetSearches.vue"))
const AIAnalystButton = defineAsyncComponent(() => import("@/components/threatIntel/AIAnalystButton.vue"))
const AIWazuhExclusionRuleButton = defineAsyncComponent(
	() => import("@/components/threatIntel/AIWazuhExclusionRuleButton.vue")
)
const AIVelociraptorArtifactRecommendationButton = defineAsyncComponent(
	() => import("@/components/threatIntel/AIVelociraptorArtifactRecommendationButton.vue")
)
const ThreatIntelProcessEvaluationProvider = defineAsyncComponent(
	() => import("@/components/threatIntel/ThreatIntelProcessEvaluationProvider.vue")
)
const ArtifactsCollect = defineAsyncComponent(() => import("@/components/artifacts/ArtifactsCollect.vue"))
const CodeSource = defineAsyncComponent(() => import("@/components/common/CodeSource.vue"))
const LicenseFeatureCheck = defineAsyncComponent(() => import("@/components/license/LicenseFeatureCheck.vue"))
const AgentDataStore = defineAsyncComponent(() => import("@/components/agents/dataStore/AgentDataStore.vue"))
const FileCollectionForm = defineAsyncComponent(
	() => import("@/components/agents/fileCollection/FileCollectionForm.vue")
)

const message = useMessage()
const loadingContext = ref(false)
const alertContext = ref<AlertContext | null>(null)
const licenseChecked = ref(false)
const licenseResponse = ref(false)

// no by-id endpoint for a single asset: we fetch the whole alert and pick the asset client-side
const { loading: loadingDetails, entity: resolvedAsset } = useEntityDetails<AlertAsset, string>({
	entity: () => asset,
	id: () => (alertId != null && assetId != null ? `${alertId}|${assetId}` : null),
	// the endpoint takes no abort signal, so the request itself is not cancellable
	fetch: () =>
		Api.incidentManagement.alerts.getAlert(alertId as number).then(res => {
			if (!res.data.success) {
				return { entity: null, message: res.data?.message || "An error occurred. Please try again later." }
			}

			return { entity: res.data.alerts?.[0]?.assets?.find(item => item.id === assetId) ?? null }
		}),
	notFoundMessage: "Asset not found",
	errorMessage: "An error occurred. Please try again later.",
	onLoaded: value => emit("loaded", value)
})

const { assets: assetContexts, loading: loadingAgent, failure: contextFailure, load: loadContext } = useAlertAssetContext()

// The agent behind the asset, matched among the alert's own customer's agents only.
const assetContext = computed(() => assetContexts.value.find(item => item.asset_id === resolvedAsset.value?.id))

// The tabs that work on the agent name all of it: another customer's agent can have the same id or host name.
const agent = computed<(AgentRef & { hostname: string }) | null>(() => {
	const { agent_id, customer_code, hostname } = assetContext.value ?? {}
	return agent_id && hostname ? { agent_id, customer_code, hostname } : null
})

// The alert names the agent too, so the recommendation button doesn't wait for the context.
const agentId = computed(() => (assetContext.value ?? resolvedAsset.value)?.agent_id)

const noAgentText = computed(() => {
	if (contextFailure.value) return "Couldn't look up this asset's agent"
	if (loadingAgent.value) return "Looking up this asset's agent…"
	if (assetContext.value?.match === "ambiguous") {
		return "Several of this customer's agents answer to this name. Use the agent's own page."
	}
	return "No agent of this customer matches this asset. If it runs one, check that the Agents page lists it under this customer."
})

const processNameList = computed<string[]>(() => alertContext.value?.context?.process_name || [])
const isInvestigationAvailable = computed(() => processNameList.value.length)
const isWazuhSource = computed(() => alertContext.value?.source?.toLowerCase() === "wazuh")

watch(
	() => resolvedAsset.value?.alert_context_id,
	alertContextId => {
		if (alertContextId != null && !alertContext.value) {
			getAlertContext(alertContextId)
		}
	},
	{ immediate: true }
)

watch(
	() => resolvedAsset.value?.alert_linked,
	alertLinked => {
		if (alertLinked != null) loadContext(alertLinked)
	},
	{ immediate: true }
)

function getAlertContext(alertContextId: number) {
	loadingContext.value = true

	Api.incidentManagement.alerts
		.getAlertContext(alertContextId)
		.then(res => {
			if (res.data.success) {
				alertContext.value = res.data?.alert_context || null
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loadingContext.value = false
		})
}
</script>
