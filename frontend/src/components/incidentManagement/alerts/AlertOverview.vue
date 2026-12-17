<template>
	<n-spin :show="loading" class="flex grow flex-col" content-class="flex grow flex-col">
		<div class="flex grow flex-col justify-between gap-4">
			<div class="content-box flex flex-col gap-4 py-3">
				<!-- A banner, not a fourth card: the card row has no room for one in the modal. -->
				<n-alert v-if="alert.escalated" type="warning" :bordered="false" data-testid="alert-escalated-notice">
					<template #icon>
						<Icon :name="EscalatedIcon" />
					</template>
					Escalated: this alert has been raised for priority handling.
				</n-alert>

				<div class="flex flex-col gap-4 sm:flex-row!">
					<CardKV :color="statusColor(alert.status)" size="lg" class="w-full grow">
						<template #key>
							<div class="flex items-center gap-2">
								<StatusIcon :status="alert.status" />
								<span>Status</span>
							</div>
						</template>
						<template #value>
							<div class="flex">
								<AlertStatusSwitch
									v-slot="{ loading: loadingStatus }"
									:alert
									@updated="updateAlert($event)"
								>
									<div
										class="flex items-center gap-3"
										:class="{
											'cursor-not-allowed': loadingStatus,
											'cursor-pointer': !loadingStatus
										}"
										data-testid="alert-status-trigger"
									>
										<span>{{ statusLabel(alert.status) }}</span>
										<n-spin
											:size="14"
											:show="loadingStatus"
											content-class="flex flex-col justify-center"
										>
											<Icon :name="EditIcon" />
										</n-spin>
									</div>
								</AlertStatusSwitch>
							</div>
						</template>
					</CardKV>

					<CardKV :color="verdictCardColor" size="lg" class="w-full grow">
						<template #key>
							<div class="flex items-center gap-2">
								<Icon :name="VerdictIcon" />
								<span>Verdict</span>
							</div>
						</template>
						<template #value>
							<div class="flex flex-col gap-1">
								<div class="flex">
									<AlertVerdictSwitch
										v-slot="{ loading: loadingVerdict }"
										:alert
										:selected-uba-context
										@opening-closed="openingClosed"
										@updated="updateAlert($event)"
									>
										<div
											class="flex items-center gap-3"
											:class="{
												'cursor-not-allowed': loadingVerdict,
												'cursor-pointer': !loadingVerdict
											}"
										>
											<span>{{ verdictLabel(alert.verdict) }}</span>
											<n-spin
												:size="14"
												:show="loadingVerdict"
												content-class="flex flex-col justify-center"
											>
												<Icon :name="EditIcon" />
											</n-spin>
										</div>
									</AlertVerdictSwitch>
								</div>
								<div v-if="alert.verdict" class="text-secondary flex flex-col gap-0.5 text-xs">
									<span v-if="alert.verdict === 'FALSE_POSITIVE'">
										{{ falsePositiveReasonLabel(alert.verdict_reason) }}
									</span>
									<span v-if="alert.verdict_note" class="italic">{{ alert.verdict_note }}</span>
									<span v-if="alert.verdict_by">Marked by {{ alert.verdict_by }}</span>
								</div>
							</div>
						</template>
					</CardKV>

					<CardKV :color="alert.assigned_to ? 'success' : undefined" size="lg" class="w-full grow">
						<template #key>
							<div class="flex items-center gap-2">
								<AssigneeIcon :assignee="alert.assigned_to" />
								<span>Assigned to</span>
							</div>
						</template>
						<template #value>
							<div class="flex">
								<AlertAssignUser
									v-slot="{ loading: loadingAssignee }"
									:alert
									@updated="updateAlert($event)"
								>
									<div
										class="flex items-center gap-3"
										:class="{
											'cursor-not-allowed': loadingAssignee,
											'cursor-pointer': !loadingAssignee
										}"
									>
										<span>{{ alert.assigned_to || "n/d" }}</span>
										<n-spin
											:size="14"
											:show="loadingAssignee"
											content-class="flex flex-col justify-center"
										>
											<Icon :name="EditIcon" />
										</n-spin>
										<EntityDetailsButton
											v-if="assignedUserId"
											:order="['open']"
											size="tiny"
											open-show-label
											:route="routeUser(assignedUserId)"
										/>
									</div>
								</AlertAssignUser>
							</div>
						</template>
					</CardKV>
				</div>

				<CustomerQuestionsPanel entity="alert" :entity-id="alert.id" :refresh-key="slaRefreshKey" />

				<ItemSlaPanel entity="alert" :item-id="alert.id" :refresh-key="slaRefreshKey" />

				<CardKV>
					<template #key>description</template>
					<template #value>
						{{ alert.alert_description ?? "-" }}
					</template>
				</CardKV>

				<AlertUbaLink v-model:selected-context="selectedUbaContext" :alert :feedback-revision />

				<AlertAssetContext :alert />

				<div class="grid-auto-fit-250 grid gap-2">
					<CardKV>
						<template #key>id</template>
						<template #value>#{{ alert.id }}</template>
					</CardKV>

					<CardKV>
						<template #key>source</template>
						<template #value>
							<code
								v-if="alert.source"
								class="text-primary cursor-pointer"
								@click="routeIncidentManagementSource(alert.source).navigate()"
							>
								{{ alert.source }}
								<Icon :name="LinkIcon" :size="13" class="relative top-0.5" />
							</code>
							<span v-else>-</span>
						</template>
					</CardKV>

					<CardKV>
						<template #key>customer code</template>
						<template #value>
							<code
								class="text-primary cursor-pointer"
								@click="routeCustomer({ code: alert.customer_code }).navigate()"
							>
								{{ alert.customer_code }}
								<Icon :name="LinkIcon" :size="13" class="relative top-0.5" />
							</code>
						</template>
					</CardKV>

					<CardKV>
						<template #key>assets</template>
						<template #value>
							{{ alert.assets.length }}
						</template>
					</CardKV>

					<CardKV>
						<template #key>comments</template>
						<template #value>
							{{ alert.comments.length }}
						</template>
					</CardKV>

					<CardKV>
						<template #key>tags</template>
						<template #value>
							<AlertTags :alert @updated="updateAlert" />
						</template>
					</CardKV>

					<CardKV v-if="linkedCases.length">
						<template #key>Linked Cases</template>
						<template #value>
							<AlertLinkedCases :alert @updated="updateAlert($event)" />
						</template>
					</CardKV>
				</div>
			</div>

			<div
				class="border-default flex flex-wrap items-center justify-between gap-2 border-t py-4"
				:class="[useFooterBackground && 'bg-secondary']"
			>
				<div class="flex flex-wrap items-center gap-2">
					<AlertCreateCaseButton v-if="!linkedCases.length" :alert @updated="updateAlert" />

					<AlertSendToChannelButton :alert />

					<AlertMergeCaseButton v-if="!linkedCases.length" :alerts="[alert]" @updated="updateAlert" />

					<!-- Velociraptor Sigma exclusions only apply to Sigma alerts (tagged at ingest), so the
					     button is hidden everywhere else rather than offered and then 404ing. -->
					<AlertExclusionRules v-if="isSigmaAlert" :alert @updated="updateAlert" />

					<!-- Open Playbooks pre-filled with this alert's extracted entities. -->
					<n-button secondary @click="routeResponseBuilder(alert.id).navigate()">
						<template #icon>
							<Icon name="carbon:flow" />
						</template>
						Run playbook
					</n-button>
				</div>

				<div class="flex flex-wrap items-center gap-2">
					<n-button type="primary" secondary :loading="investigating" @click="handleInvestigate()">
						<template #icon>
							<Icon name="carbon:machine-learning-model" />
						</template>
						Investigate with AI Analyst
					</n-button>

					<n-button type="error" secondary @click="handleDelete()">
						<template #icon>
							<Icon :name="TrashIcon" />
						</template>
						Delete
					</n-button>
				</div>
			</div>
		</div>
	</n-spin>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import type { Alert } from "@/types/incidentManagement/alerts"
import { NAlert, NButton, NSpin, useDialog, useMessage } from "naive-ui"
import { computed, defineAsyncComponent, ref, toRefs, watch } from "vue"
import Api from "@/api"
import CardKV from "@/components/common/cards/CardKV.vue"
import EntityDetailsButton from "@/components/common/EntityDetailsButton.vue"
import Icon from "@/components/common/Icon.vue"
import { statusColor, statusLabel } from "@/components/incidentManagement/common/status"
import CustomerQuestionsPanel from "@/components/incidentManagement/customerQuestions/CustomerQuestionsPanel.vue"
import ItemSlaPanel from "@/components/socManagement/ItemSlaPanel.vue"
import { useNavigation } from "@/composables/useNavigation"
import { getApiErrorMessage } from "@/utils"
import AssigneeIcon from "../common/AssigneeIcon.vue"
import StatusIcon from "../common/StatusIcon.vue"
import AlertAssignUser from "./AlertAssignUser.vue"
import AlertStatusSwitch from "./AlertStatusSwitch.vue"
import AlertTags from "./AlertTags.vue"
import AlertVerdictSwitch from "./AlertVerdictSwitch.vue"
import { falsePositiveReasonLabel, handleDeleteAlert, verdictLabel } from "./utils"

const props = defineProps<{ alert: Alert; useFooterBackground?: boolean }>()
const emit = defineEmits<{
	(e: "deleted"): void
	(e: "updated", value: Alert): void
}>()
const AlertCreateCaseButton = defineAsyncComponent(() => import("./AlertCreateCaseButton.vue"))
const AlertSendToChannelButton = defineAsyncComponent(() => import("./AlertSendToChannelButton.vue"))
const AlertMergeCaseButton = defineAsyncComponent(() => import("./AlertMergeCaseButton.vue"))
const AlertExclusionRules = defineAsyncComponent(() => import("./AlertExclusionRules.vue"))
const AlertLinkedCases = defineAsyncComponent(() => import("./AlertLinkedCases.vue"))
const AlertUbaLink = defineAsyncComponent(() => import("./AlertUbaLink.vue"))
const AlertAssetContext = defineAsyncComponent(() => import("./AlertAssetContext.vue"))

const { alert } = toRefs(props)

// Untriaged stays uncoloured: it is the default state of every alert, so tinting it would
// make the whole list look flagged.
const verdictCardColor = computed(() => {
	if (alert.value.verdict === "FALSE_POSITIVE") return "warning"
	if (alert.value.verdict === "TRUE_POSITIVE") return "danger"
	return undefined
})

const TrashIcon = "carbon:trash-can"
const VerdictIcon = "carbon:task-view"
// The icon cases use for escalation (CaseTimelineFeed), so the two read alike.
const EscalatedIcon = "carbon:warning-alt"
const LinkIcon = "carbon:launch"
const EditIcon = "uil:edit-alt"

const { routeCustomer, routeIncidentManagementSource, routeResponseBuilder, routeUser } = useNavigation()
const dialog = useDialog()
const message = useMessage()
const loading = ref(false)
const investigating = ref(false)
const assignedUserId = ref<number | null>(null)
const linkedCases = computed(() => alert.value.linked_cases)
// Any change a person makes can stop an SLA clock (#1187): reload the clocks after it.
const slaRefreshKey = computed(() =>
	[
		alert.value.status,
		alert.value.assigned_to,
		alert.value.verdict,
		alert.value.comments?.length,
		linkedCases.value?.length
	].join("|")
)
const isSigmaAlert = computed(() => alert.value.tags.some(o => o.tag === "sigma-alert"))

function resolveAssignedUserId(username: string | null) {
	if (!username) {
		assignedUserId.value = null
		return
	}

	Api.users.getUsers({}).then(res => {
		const user = res.data.users?.find(u => u.username === username)
		assignedUserId.value = user?.id ?? null
	})
}

watch(() => alert.value.assigned_to, resolveAssignedUserId, { immediate: true })

const selectedUbaContext = ref<number>()
const feedbackRevision = ref(0)

function openingClosed(contextId: number) {
	selectedUbaContext.value = contextId
	feedbackRevision.value++
}

function updateAlert(updatedAlert: Alert) {
	emit("updated", updatedAlert)
}

function handleDelete() {
	if (alert.value) {
		handleDeleteAlert({
			alert: alert.value,
			cbBefore: () => {
				loading.value = true
			},
			cbSuccess: () => {
				emit("deleted")
			},
			cbAfter: () => {
				loading.value = false
			},
			message,
			dialog
		})
	}
}

function handleInvestigate() {
	if (!alert.value) return
	investigating.value = true

	Api.talon
		.investigate({
			alert_id: alert.value.id,
			customer_code: alert.value.customer_code,
			sender: "copilot"
		})
		.then(res => {
			if (res.data.success) {
				message.success(res.data.message || "Investigation triggered successfully")
			} else {
				message.warning(res.data.message || "Failed to trigger investigation")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "Failed to trigger investigation")
		})
		.finally(() => {
			investigating.value = false
		})
}
</script>
