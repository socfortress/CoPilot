<template>
	<n-popover
		v-if="alerts.length"
		v-model:show="show"
		trigger="click"
		placement="bottom-start"
		to="body"
		:show-arrow="false"
		:style="{ padding: 0 }"
	>
		<template #trigger>
			<AlertCardField label="Alerts" :extra="alerts.length" :open="show" data-testid="case-card-alerts">
				<span class="text-default min-w-0 truncate font-mono text-[12.5px]">{{ shown }}</span>
				<span v-if="alerts.length > SHOWN" class="text-primary shrink-0 font-mono text-xs">
					+{{ alerts.length - SHOWN }}
				</span>
			</AlertCardField>
		</template>

		<AlertCardPanel title="Alerts" :count="alerts.length" width="400px">
			<template v-if="alerts.length > SEARCH_FROM" #search>
				<n-input
					v-model:value="search"
					size="small"
					placeholder="id or name"
					clearable
					aria-label="Find an alert of the case"
				/>
			</template>
			<div v-for="item of filtered" :key="item.id" class="panel-row" data-testid="case-card-alert-row">
				<span class="panel-row-name">
					<span class="text-primary shrink-0 font-mono">#{{ item.id }}</span>
					<span
						class="size-1.5 shrink-0 rounded-full"
						:style="{ backgroundColor: statusTone(item.status) }"
						:title="statusLabel(item.status)"
					/>
					<span class="truncate" :title="item.alert_name">{{ item.alert_name }}</span>
				</span>
				<span class="flex items-center gap-1.5">
					<!-- Inside the panel (`:to="false"`), so confirming isn't a click outside that closes it. -->
					<n-popconfirm positive-text="Unlink" :to="false" @positive-click="unlink(item.id)">
						<template #trigger>
							<n-button
								quaternary
								size="tiny"
								:loading="unlinkingId === item.id"
								:aria-label="`Unlink alert #${item.id}`"
								title="Unlink"
							>
								<template #icon>
									<Icon :name="UnlinkIcon" />
								</template>
							</n-button>
						</template>
						Unlink alert #{{ item.id }} from this case?
					</n-popconfirm>
					<EntityDetailsButton
						size="tiny"
						:view-show-label="false"
						:route="routeIncidentManagementAlerts(item.id)"
						@view="openAlert(item.id)"
					/>
				</span>
			</div>
			<div v-if="!filtered.length" class="panel-empty">No alert matches “{{ search }}”.</div>
		</AlertCardPanel>
	</n-popover>
	<AlertCardField v-else label="Alerts" :extra="0" :interactive="false">
		<span class="text-secondary">None</span>
	</AlertCardField>

	<n-modal
		v-model:show="showAlert"
		:style="{ maxWidth: 'min(850px, 90vw)', minHeight: 'min(540px, 90vh)', overflow: 'hidden' }"
	>
		<n-card
			content-class="flex flex-col p-0!"
			:title="selectedAlert ? truncate(selectedAlert.alert_name, { length: 50 }) : ''"
			closable
			:bordered="false"
			segmented
			role="modal"
			@close="showAlert = false"
		>
			<template #header-extra>
				<ModalPageButton
					:route="selectedAlert ? routeIncidentManagementAlerts(selectedAlert.id) : null"
					label="Open the alert's page"
					@navigate="showAlert = false"
				/>
			</template>
			<AlertDetails v-if="selectedAlert" :alert-data="selectedAlert" @updated="alertUpdated($event)" />
		</n-card>
	</n-modal>
</template>

<script setup lang="ts">
// The case card's Alerts cell: the first two ids and "+N"; a click lists every alert of the case with its
// status, to view in a modal, open on its page or unlink (asked first). It replaces the folding list of
// alert cards (#1316), the mirror of the alert card's Cases cell.
import type { ApiError } from "@/types/common"
import type { Alert } from "@/types/incidentManagement/alerts"
import type { Case } from "@/types/incidentManagement/cases"
import truncate from "lodash/truncate"
import { NButton, NCard, NInput, NModal, NPopconfirm, NPopover, useMessage } from "naive-ui"
import { computed, defineAsyncComponent, ref, watch } from "vue"
import Api from "@/api"
import EntityDetailsButton from "@/components/common/EntityDetailsButton.vue"
import Icon from "@/components/common/Icon.vue"
import ModalPageButton from "@/components/common/ModalPageButton.vue"
import { statusLabel } from "@/components/incidentManagement/common/status"
import { useNavigation } from "@/composables/useNavigation"
import { getApiErrorMessage } from "@/utils"
import AlertCardField from "../../alerts/card/AlertCardField.vue"
import AlertCardPanel from "../../alerts/card/AlertCardPanel.vue"
import { statusTone } from "../../alerts/card/tone"

const { caseData } = defineProps<{ caseData: Case }>()

const emit = defineEmits<{
	(e: "updated", value: Case): void
}>()

const AlertDetails = defineAsyncComponent(() => import("../../alerts/AlertDetails.vue"))

const SHOWN = 2
const SEARCH_FROM = 5
const UnlinkIcon = "carbon:unlink"
const { routeIncidentManagementAlerts } = useNavigation()
const message = useMessage()
const show = ref(false)
const search = ref("")
const showAlert = ref(false)
const selectedId = ref<number | null>(null)
const unlinkingId = ref<number | null>(null)

const alerts = computed(() => caseData.alerts || [])
const shown = computed(() =>
	alerts.value
		.slice(0, SHOWN)
		.map(a => `#${a.id}`)
		.join(" ")
)
const filtered = computed(() => {
	const needle = search.value.trim().toLowerCase().replace(/^#/, "")
	if (!needle) return alerts.value
	return alerts.value.filter(a => String(a.id).includes(needle) || a.alert_name.toLowerCase().includes(needle))
})
const selectedAlert = computed(() => alerts.value.find(a => a.id === selectedId.value) ?? null)

function openAlert(alertId: number) {
	selectedId.value = alertId
	show.value = false
	showAlert.value = true
}

function alertUpdated(updated: Alert) {
	emit("updated", { ...caseData, alerts: alerts.value.map(a => (a.id === updated.id ? updated : a)) })
}

async function unlink(alertId: number) {
	unlinkingId.value = alertId
	try {
		const res = await Api.incidentManagement.cases.unlinkCase(alertId, caseData.id)
		if (res.data.success) {
			emit("updated", { ...caseData, alerts: alerts.value.filter(a => a.id !== alertId) })
			message.success(res.data?.message || "Alert unlinked successfully")
		} else {
			message.warning(res.data?.message || "An error occurred. Please try again later.")
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
	} finally {
		unlinkingId.value = null
	}
}

watch(show, open => {
	if (!open) search.value = ""
})
</script>
