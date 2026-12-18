<template>
	<div>
		<CardEntity v-if="compact" :loading :embedded hoverable size="small" :highlighted="highlight">
			<template v-if="alert" #headerMain>
				<div class="flex items-center gap-4">
					<div v-if="selectable">
						<n-checkbox :checked @click.stop="emit('check', !checked)" />
					</div>
					<div class="flex items-center gap-2">
						<span>#{{ alert.id }} - {{ alert.source }}</span>
					</div>
				</div>
			</template>

			<template v-if="alert?.alert_creation_time" #headerExtra>
				<span>{{ formatDate(alert.alert_creation_time, dFormats.datetime) }}</span>
			</template>

			<template v-if="alert" #default>
				{{ alert.alert_name }}
			</template>

			<template v-if="alert" #mainExtra>
				<div class="flex flex-wrap items-center justify-between gap-3">
					<div class="flex flex-wrap items-center gap-3">
						<CustomerQuestionBadge entity="alert" :entity-id="alert.id" size="small" />
						<Badge type="splitted" size="small" bright :color="statusColor(alert.status)">
							<template #iconLeft>
								<StatusIcon :status="alert.status" />
							</template>
							<template #label>Status</template>
							<template #value>
								<div class="flex items-center gap-2">
									{{ statusLabel(alert.status) }}
								</div>
							</template>
						</Badge>

						<n-tooltip v-if="alert.priority" :disabled="!alert.priority_reason" :style="{ maxWidth: '360px' }">
							<template #trigger>
								<Badge type="splitted" size="small" data-testid="alert-priority-badge">
									<template #label>Priority</template>
									<template #value>
										<PriorityTag :priority="alert.priority" :change="alert.priority_change" />
									</template>
								</Badge>
							</template>
							{{ alert.priority_reason }}
						</n-tooltip>

						<Badge v-if="alert.severity" type="splitted" size="small">
							<template #label>Severity</template>
							<template #value>
								<SeverityTag :severity="alert.severity" />
							</template>
						</Badge>

						<Badge
							v-if="alert.escalated"
							type="splitted"
							size="small"
							bright
							color="warning"
							data-testid="alert-escalated-badge"
						>
							<template #iconLeft>
								<Icon :name="EscalatedIcon" :size="13" />
							</template>
							<template #value>Escalated</template>
						</Badge>

						<Badge type="splitted" size="small" bright :color="alert.assigned_to ? 'success' : undefined">
							<template #iconLeft>
								<AssigneeIcon :assignee="alert.assigned_to" />
							</template>
							<template #label>Assignee</template>
							<template #value>
								<div class="flex items-center gap-2">
									{{ alert.assigned_to || "n/d" }}
								</div>
							</template>
						</Badge>
					</div>

					<EntityDetailsButton
						size="tiny"
						:route="routeIncidentManagementAlerts(alert.id)"
						@view="openDetails()"
					/>
				</div>
			</template>
		</CardEntity>

		<CardEntity
			v-else
			:loading
			:embedded
			hoverable
			:highlighted="highlight"
			main-box-class="p-0! gap-0!"
			card-entity-class="alert-card"
		>
			<div v-if="alert" class="alert-card-body" data-testid="alert-card">
				<div class="alert-card-top">
					<n-checkbox
						v-if="selectable"
						:checked
						aria-label="Select alert"
						@click.stop="emit('check', !checked)"
					/>
					<span class="alert-card-id">#{{ alert.id }} · {{ alert.source }}</span>
					<span class="grow" />
					<span v-if="alert.escalated" class="alert-card-flag" data-testid="alert-escalated-badge">
						<Icon :name="EscalatedIcon" :size="12" />
						Escalated
					</span>
					<CustomerQuestionBadge entity="alert" :entity-id="alert.id" flag />
					<n-popover
						v-if="alert.alert_creation_time"
						overlap
						placement="top-end"
						class="max-h-60"
						scrollable
						to="body"
					>
						<template #trigger>
							<span class="alert-card-time" tabindex="0">
								{{ formatDate(alert.alert_creation_time, dFormats.datetime) }}
								<Icon :name="TimeIcon" :size="14" />
							</span>
						</template>
						<div class="flex flex-col px-1 py-2">
							<AlertTimeline :alert />
						</div>
					</n-popover>
				</div>

				<div class="alert-card-head">
					<AlertPriorityPill
						v-if="alert.priority || alert.severity"
						:priority="alert.priority"
						:change="alert.priority_change"
						:severity="alert.severity"
						:reason="alert.priority_reason"
					/>
					<h3 class="alert-card-title">{{ alert.alert_name }}</h3>
				</div>

				<div class="alert-card-grid">
					<AlertStatusSwitch v-slot="{ loading: saving, open }" :alert @updated="updateAlert($event)">
						<AlertCardField label="Status" :open :loading="saving" data-testid="alert-card-status">
							<span class="size-1.5 shrink-0 rounded-full" :style="{ backgroundColor: statusTone(alert.status) }" />
							<span class="truncate">{{ statusLabel(alert.status) }}</span>
						</AlertCardField>
					</AlertStatusSwitch>

					<AlertVerdictSwitch v-slot="{ loading: saving, open }" :alert @updated="updateAlert($event)">
						<AlertCardField label="Verdict" :open :loading="saving" data-testid="alert-card-verdict">
							<span
								v-if="verdictTone(alert.verdict)"
								class="size-1.5 shrink-0 rounded-full"
								:style="{ backgroundColor: verdictTone(alert.verdict) ?? undefined }"
							/>
							<span class="truncate" :class="{ 'text-secondary': !alert.verdict }">
								{{ verdictLabel(alert.verdict) }}
							</span>
						</AlertCardField>
					</AlertVerdictSwitch>

					<AlertAssignUser v-slot="{ loading: saving, open }" :alert @updated="updateAlert($event)">
						<AlertCardField label="Assignee" :open :loading="saving" data-testid="alert-card-assignee">
							<span class="truncate" :class="{ 'text-secondary': !alert.assigned_to }">
								{{ alert.assigned_to || "Unassigned" }}
							</span>
						</AlertCardField>
					</AlertAssignUser>

					<AlertCardCustomer :customer-code="alert.customer_code" />
					<AlertCardAssets :alert-id="alert.id" :assets="alert.assets || []" />
					<AlertCardCases :alert @updated="updateAlert($event)" />
				</div>

				<div class="alert-card-footer">
					<n-button
						quaternary
						size="tiny"
						title="Comments: opens the alert on its Comments tab"
						data-testid="alert-card-comments"
						@click.stop="openDetails('Comments')"
					>
						<template #icon>
							<Icon :name="CommentsIcon" />
						</template>
						{{ commentsCount }}
						<span class="alert-card-word">{{ commentsCount === 1 ? "comment" : "comments" }}</span>
					</n-button>
					<n-button
						quaternary
						size="tiny"
						title="Indicators of compromise: opens the alert on its IoCs tab"
						data-testid="alert-card-iocs"
						@click.stop="openDetails('IoCs')"
					>
						<template #icon>
							<Icon :name="IoCsIcon" />
						</template>
						{{ iocsCount }}
						<span class="alert-card-word">{{ iocsCount === 1 ? "IoC" : "IoCs" }}</span>
					</n-button>

					<div class="alert-card-tags">
						<span v-for="tag of alert.tags" :key="tag.tag">#{{ tag.tag }}</span>
					</div>

					<div class="flex items-center gap-1.5">
						<n-dropdown trigger="click" :options="moreOptions" placement="bottom-end" @select="onMore">
							<n-button quaternary size="tiny" aria-label="More actions" title="More actions" @click.stop>
								<template #icon>
									<Icon :name="MoreIcon" />
								</template>
							</n-button>
						</n-dropdown>
						<EntityDetailsButton
							size="tiny"
							:route="routeIncidentManagementAlerts(alert.id)"
							@view="openDetails()"
						/>
					</div>
				</div>
			</div>
		</CardEntity>

		<n-modal
			v-model:show="showDetails"
			:style="{ maxWidth: 'min(850px, 90vw)', minHeight: 'min(540px, 90vh)', overflow: 'hidden' }"
			display-directive="show"
		>
			<n-card
				content-class="flex flex-col p-0!"
				:title="alertNameTruncated"
				closable
				:bordered="false"
				segmented
				role="modal"
				@close="closeDetails()"
			>
				<template #header-extra>
					<ModalPageButton
						:route="alert ? routeIncidentManagementAlerts(alert.id) : null"
						label="Open the alert's page"
						@navigate="closeDetails()"
					/>
				</template>
				<AlertDetails
					v-if="alert"
					v-model:tab="detailsTab"
					:alert-data="alert"
					@deleted="emitDelete()"
					@updated="updateAlert($event)"
				/>
			</n-card>
		</n-modal>
	</div>
</template>

<script setup lang="ts">
import type { DropdownOption } from "naive-ui"
import type { ApiError } from "@/types/common"
import type { Alert } from "@/types/incidentManagement/alerts"
import _clone from "lodash/cloneDeep"
import _truncate from "lodash/truncate"
import {
	NButton,
	NCard,
	NCheckbox,
	NDropdown,
	NModal,
	NPopover,
	NTooltip,
	useDialog,
	useMessage
} from "naive-ui"
import { computed, h, onMounted, ref, toRefs, watch } from "vue"
import Api from "@/api"
import Badge from "@/components/common/Badge.vue"
import CardEntity from "@/components/common/cards/CardEntity.vue"
import EntityDetailsButton from "@/components/common/EntityDetailsButton.vue"
import Icon from "@/components/common/Icon.vue"
import ModalPageButton from "@/components/common/ModalPageButton.vue"
import { statusColor, statusLabel } from "@/components/incidentManagement/common/status"
import SeverityTag from "@/components/socManagement/ui/SeverityTag.vue"
import { useNavigation } from "@/composables/useNavigation"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import { formatDate } from "@/utils/format"
import AssigneeIcon from "../common/AssigneeIcon.vue"
import StatusIcon from "../common/StatusIcon.vue"
import CustomerQuestionBadge from "../customerQuestions/CustomerQuestionBadge.vue"
import AlertAssignUser from "./AlertAssignUser.vue"
import AlertDetails from "./AlertDetails.vue"
import AlertStatusSwitch from "./AlertStatusSwitch.vue"
import AlertTimeline from "./AlertTimeline.vue"
import AlertVerdictSwitch from "./AlertVerdictSwitch.vue"
import AlertCardAssets from "./card/AlertCardAssets.vue"
import AlertCardCases from "./card/AlertCardCases.vue"
import AlertCardCustomer from "./card/AlertCardCustomer.vue"
import AlertCardField from "./card/AlertCardField.vue"
import AlertPriorityPill from "./card/AlertPriorityPill.vue"
import { statusTone, verdictTone } from "./card/tone"
import PriorityTag from "./PriorityTag.vue"
import { handleDeleteAlert, verdictLabel } from "./utils"

const props = defineProps<{
	alertData?: Alert
	alertId?: number
	compact?: boolean
	embedded?: boolean
	detailsOnMounted?: boolean
	highlight?: boolean
	selectable?: boolean
	checked?: boolean
}>()

const emit = defineEmits<{
	(e: "check", value: boolean): void
	(e: "opened"): void
	(e: "deleted"): void
	(e: "updated", value: Alert): void
}>()

const { alertData, alertId, compact, embedded, detailsOnMounted, highlight, selectable, checked } = toRefs(props)

const TimeIcon = "carbon:time"
// The icon cases use for escalation (CaseTimelineFeed), so the two read alike.
const EscalatedIcon = "carbon:warning-alt"
const CommentsIcon = "carbon:chat"
const IoCsIcon = "carbon:ibm-watson-discovery"
const MoreIcon = "carbon:overflow-menu-horizontal"
const CopyIcon = "carbon:copy-link"
const DeleteIcon = "carbon:trash-can"

const { routeIncidentManagementAlerts } = useNavigation()
const dialog = useDialog()
const message = useMessage()
const loading = ref(false)
const showDetails = ref(false)
const detailsTab = ref("Overview")
const dFormats = useSettingsStore().dateFormat
const alert = ref<Alert | null>(null)
const alertNameTruncated = computed(() => _truncate(alert.value?.alert_name, { length: 50 }))
const commentsCount = computed(() => alert.value?.comments?.length || 0)
const iocsCount = computed(() => alert.value?.iocs?.length || 0)

const moreOptions: DropdownOption[] = [
	{ key: "copy-link", label: "Copy link", icon: () => h(Icon, { name: CopyIcon }) },
	{ type: "divider", key: "divider" },
	{ key: "delete", label: "Delete", icon: () => h(Icon, { name: DeleteIcon }) }
]

function onMore(key: string) {
	if (key === "copy-link") copyLink()
	if (key === "delete") handleDelete()
}

async function copyLink() {
	if (!alert.value) return
	try {
		await navigator.clipboard.writeText(routeIncidentManagementAlerts(alert.value.id).fullUrl())
		message.success("Link copied")
	} catch {
		message.error("Couldn't copy the link")
	}
}

function updateAlert(updatedAlert: Alert) {
	alert.value = updatedAlert
	emit("updated", updatedAlert)
}

function getAlert(alertId: number) {
	loading.value = true

	Api.incidentManagement.alerts
		.getAlert(alertId)
		.then(res => {
			if (res.data.success) {
				alert.value = res.data?.alerts?.[0] || null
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

function handleDelete() {
	if (alert.value) {
		handleDeleteAlert({
			alert: alert.value,
			cbBefore: () => {
				loading.value = true
			},
			cbSuccess: () => {
				emitDelete()
			},
			cbAfter: () => {
				loading.value = false
			},
			message,
			dialog
		})
	}
}

function emitDelete() {
	showDetails.value = false
	emit("deleted")
}

/** Opens the alert in the modal, on a given tab (the footer's counts open Comments and IoCs). */
function openDetails(tab = "Overview") {
	detailsTab.value = tab
	emit("opened")
	showDetails.value = true
}

function closeDetails() {
	showDetails.value = false
}

watch(
	[alertId, alertData],
	() => {
		if (alertId.value) {
			getAlert(alertId.value)
		} else if (alertData.value?.id && alertData.value?.linked_cases === undefined) {
			getAlert(alertData.value.id)
		} else if (alertData.value) {
			alert.value = _clone(alertData.value)
		}
	},
	{ immediate: true }
)

onMounted(() => {
	if (detailsOnMounted.value) {
		openDetails()
	}
})
</script>

<style lang="scss" scoped>
.alert-card-body {
	// The grid folds to two columns on the card's own width, not the window's: a modal or a side list is
	// narrow on a wide screen too.
	container-type: inline-size;

	.alert-card-top {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 10px;
		padding: 12px 16px 0;
		font-family: var(--font-family-mono);
		font-size: 12px;
		color: var(--fg-secondary-color);
	}

	.alert-card-flag {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		height: 18px;
		padding: 0 6px;
		border: 1px solid rgba(var(--warning-color-rgb) / 0.45);
		border-radius: var(--border-radius-small);
		font-size: 10px;
		letter-spacing: 0.06em;
		text-transform: uppercase;
		color: var(--warning-color);
		white-space: nowrap;
	}

	.alert-card-time {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: 2px 4px;
		margin-right: -4px;
		border-radius: var(--border-radius-small);
		cursor: help;
		white-space: nowrap;

		&:hover,
		&:focus-visible {
			background-color: var(--hover-color);
			color: var(--fg-default-color);
			outline: none;
		}
	}

	.alert-card-head {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 8px;
		padding: 10px 16px 14px;
	}

	.alert-card-title {
		margin: 0;
		font-size: 15px;
		font-weight: 600;
		line-height: 1.35;
		color: var(--fg-default-color);
		word-break: break-word;
	}

	.alert-card-grid {
		display: grid;
		grid-template-columns: repeat(6, minmax(0, 1fr));
		border-top: 1px solid var(--border-color);

		// Dividers as shadows: the switches add non-element nodes beside their cells, so :last-child can't
		// find the last cell; the card clips the shadow that falls on its own edge.
		:deep(.alert-card-field) {
			box-shadow:
				1px 0 0 var(--border-color),
				0 1px 0 var(--border-color);
		}
	}

	.alert-card-footer {
		display: flex;
		align-items: center;
		gap: 4px;
		padding: 7px 10px 7px 8px;
		border-top: 1px solid var(--border-color);
		background-color: var(--bg-body-color);

		.alert-card-word {
			margin-left: 4px;
		}
	}

	.alert-card-tags {
		display: flex;
		flex: 1;
		flex-wrap: wrap;
		gap: 4px 10px;
		min-width: 0;
		margin-left: 6px;
		padding-left: 10px;
		border-left: 1px solid var(--border-color);
		font-family: var(--font-family-mono);
		font-size: 12px;
		color: var(--fg-secondary-color);

		&:empty {
			border-left: none;
		}
	}

	@container (max-width: 620px) {
		.alert-card-grid {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}

		.alert-card-tags {
			visibility: hidden;
		}

		.alert-card-footer .alert-card-word {
			display: none;
		}
	}
}
</style>
