<template>
	<n-spin :show="loading" class="flex grow flex-col" content-class="flex grow flex-col">
		<n-tabs
			v-if="alert"
			v-model:value="activeTab"
			type="line"
			animated
			:tabs-padding="fullWidth ? 0 : 24"
			class="grow"
			pane-wrapper-class="flex grow flex-col"
		>
			<n-tab-pane name="Overview" tab="Overview" display-directive="show:lazy" class="flex grow flex-col">
				<div :class="fullWidth ? 'p-0 pt-1' : 'p-6 pt-1'">
					<AlertOverview :alert @updated="updateAlert($event)" @deleted="emit('deleted')" />
				</div>
			</n-tab-pane>
			<n-tab-pane name="AiAnalyst" display-directive="show:lazy">
				<template #tab>
					<div class="flex items-center gap-1.5">
						<Icon name="carbon:machine-learning-model" :size="14" class="text-primary" />
						<span>AI Analyst</span>
						<span v-if="hasAiReport" class="bg-primary inline-block h-2 w-2 animate-pulse rounded-full" />
					</div>
				</template>
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<AlertAiAnalyst :alert-id="alert.id" />
				</div>
			</n-tab-pane>
			<n-tab-pane name="Timeline" tab="Timeline" display-directive="show:lazy">
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<AlertTimeline :alert />
				</div>
			</n-tab-pane>
			<n-tab-pane name="Assets" tab="Assets" display-directive="show:lazy">
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<AlertAssetsList :assets="alert.assets" />
				</div>
			</n-tab-pane>
			<n-tab-pane name="Comments" tab="Comments" display-directive="show:lazy">
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<AlertCommentsList
						:comments="alert.comments"
						:alert-id="alert.id"
						@updated="updateComments($event)"
					/>
				</div>
			</n-tab-pane>
			<n-tab-pane name="IoCs" tab="IoCs" display-directive="show:lazy">
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<AlertIoCsList
						:iocs="alert.iocs"
						:alert-id="alert.id"
						:customer-code="alert.customer_code"
						@updated="updateIos($event)"
					/>
				</div>
			</n-tab-pane>
			<n-tab-pane name="Correlation" display-directive="show:lazy">
				<template #tab>
					<div class="flex items-center gap-1.5">
						<Icon name="carbon:assembly-cluster" :size="14" class="text-primary" />
						<span>Correlation</span>
					</div>
				</template>
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<AlertCorrelation
						:alert-id="alert.id"
						:customer-code="alert.customer_code"
						@updated="getAlert(alert.id)"
					/>
				</div>
			</n-tab-pane>
			<n-tab-pane name="TryMcp" display-directive="show:lazy">
				<template #tab>
					<div class="flex items-center gap-1.5">
						<Icon name="carbon:bot" :size="14" class="text-primary" />
						<span>Try MCP</span>
					</div>
				</template>
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<AlertTryMcp :alert />
				</div>
			</n-tab-pane>
		</n-tabs>
	</n-spin>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import type { Alert, AlertComment, AlertIOC } from "@/types/incidentManagement/alerts"
import _clone from "lodash/cloneDeep"
import { NSpin, NTabPane, NTabs, useMessage } from "naive-ui"
import { defineAsyncComponent, onBeforeMount, ref, toRefs } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"

const props = defineProps<{
	alertData?: Alert
	alertId?: number
	fullWidth?: boolean
}>()
const emit = defineEmits<{
	(e: "deleted"): void
	(e: "loaded", value: Alert): void
	(e: "updated", value: Alert): void
}>()
const AlertTimeline = defineAsyncComponent(() => import("./AlertTimeline.vue"))
const AlertAssetsList = defineAsyncComponent(() => import("./AlertAssetsList.vue"))
const AlertCommentsList = defineAsyncComponent(() => import("./AlertCommentsList.vue"))
const AlertIoCsList = defineAsyncComponent(() => import("./AlertIoCsList.vue"))
const AlertOverview = defineAsyncComponent(() => import("./AlertOverview.vue"))
const AlertAiAnalyst = defineAsyncComponent(() => import("./AlertAiAnalyst.vue"))
const AlertTryMcp = defineAsyncComponent(() => import("./AlertTryMcp.vue"))
const AlertCorrelation = defineAsyncComponent(() => import("./AlertCorrelation.vue"))

const { alertData, alertId } = toRefs(props)

const message = useMessage()
const loading = ref(false)
const alert = ref<Alert | null>(null)
// The open tab; a card opens the modal on Comments or IoCs by binding `v-model:tab`.
const activeTab = defineModel<string>("tab", { default: "Overview" })
const hasAiReport = ref(false)

function updateAlert(updatedAlert: Alert) {
	alert.value = updatedAlert
	emit("updated", updatedAlert)
}

function updateComments(comments: AlertComment[]) {
	if (alert.value) {
		alert.value.comments = comments
		emit("updated", alert.value)
	}
}
function updateIos(iocs: AlertIOC[]) {
	if (alert.value) {
		alert.value.iocs = iocs
		emit("updated", alert.value)
	}
}

function checkAiReport(alertId: number) {
	Api.talon
		.getJob(alertId)
		.then(res => {
			if (res.data.success && res.data.data?.reports?.length) {
				hasAiReport.value = true
				// Only from the default tab: a card that asked for Comments or IoCs keeps it.
				if (activeTab.value === "Overview") activeTab.value = "AiAnalyst"
			}
		})
		.catch(() => {
			// No report — stay on Overview
		})
}

function getAlert(alertId: number) {
	loading.value = true

	Api.incidentManagement.alerts
		.getAlert(alertId)
		.then(res => {
			if (res.data.success) {
				alert.value = res.data?.alerts?.[0] || null
				if (alert.value) emit("loaded", alert.value)
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loading.value = false
		})
}

onBeforeMount(() => {
	if (alertId.value) {
		getAlert(alertId.value)
		checkAiReport(alertId.value)
	} else if (alertData.value) {
		alert.value = _clone(alertData.value)
		emit("loaded", alert.value)
		checkAiReport(alertData.value.id)
	}
})
</script>
