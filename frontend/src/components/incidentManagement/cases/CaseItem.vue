<template>
	<div>
		<CardEntity v-if="compact" :loading :embedded hoverable size="small" :highlighted="highlight">
			<template v-if="caseEntity" #headerMain>
				<span>#{{ caseEntity.id }}</span>
			</template>
			<template v-if="caseEntity?.case_creation_time" #headerExtra>
				<span>{{ formatDate(caseEntity.case_creation_time, dFormats.datetime) }}</span>
			</template>

			<template v-if="caseEntity" #default>
				{{ caseEntity.case_name }}
			</template>

			<template v-if="caseEntity" #mainExtra>
				<div class="flex flex-wrap items-center justify-between gap-3">
					<div class="flex flex-wrap items-center gap-3">
						<CustomerQuestionBadge entity="case" :entity-id="caseEntity.id" size="small" />
						<Badge type="splitted" size="small" bright :color="statusColor(caseEntity.case_status)">
							<template #iconLeft>
								<StatusIcon :status="caseEntity.case_status" />
							</template>
							<template #label>Status</template>
							<template #value>
								<div class="flex items-center gap-2">
									{{ statusLabel(caseEntity.case_status) }}
								</div>
							</template>
						</Badge>

						<Badge
							type="splitted"
							size="small"
							bright
							:color="caseEntity.assigned_to ? 'success' : undefined"
						>
							<template #iconLeft>
								<AssigneeIcon :assignee="caseEntity.assigned_to" />
							</template>
							<template #label>Assignee</template>
							<template #value>
								<div class="flex items-center gap-2">
									{{ caseEntity.assigned_to || "n/d" }}
								</div>
							</template>
						</Badge>
					</div>

					<EntityDetailsButton
						size="tiny"
						:route="routeIncidentManagementCases(caseEntity.id)"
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
			card-entity-class="case-card"
		>
			<div v-if="caseEntity" class="case-card-body" data-testid="case-card">
				<div class="case-card-top">
					<span class="case-card-id">#{{ caseEntity.id }}</span>
					<span class="grow" />
					<CustomerQuestionBadge entity="case" :entity-id="caseEntity.id" flag />
					<span v-if="caseEntity.case_creation_time" class="case-card-time" title="Created">
						{{ formatDate(caseEntity.case_creation_time, dFormats.datetime) }}
						<Icon :name="TimeIcon" :size="14" />
					</span>
				</div>

				<h3 class="case-card-title">{{ caseEntity.case_name }}</h3>

				<div class="case-card-grid">
					<CaseStatusSwitch
						v-slot="{ loading: saving, open }"
						:case-data="caseEntity"
						@updated="updateCase($event)"
					>
						<AlertCardField label="Status" :open :loading="saving" data-testid="case-card-status">
							<span
								class="size-1.5 shrink-0 rounded-full"
								:style="{ backgroundColor: statusTone(caseEntity.case_status) }"
							/>
							<span class="truncate">{{ statusLabel(caseEntity.case_status) }}</span>
						</AlertCardField>
					</CaseStatusSwitch>

					<CaseAssignUser
						v-slot="{ loading: saving, open }"
						:case-data="caseEntity"
						@updated="updateCase($event)"
					>
						<AlertCardField label="Assignee" :open :loading="saving" data-testid="case-card-assignee">
							<span class="truncate" :class="{ 'text-secondary': !caseEntity.assigned_to }">
								{{ caseEntity.assigned_to || "Unassigned" }}
							</span>
						</AlertCardField>
					</CaseAssignUser>

					<CaseSeveritySelect
						v-slot="{ loading: saving, open }"
						:case-data="caseEntity"
						@updated="updateCase($event)"
					>
						<AlertCardField label="Severity" :open :loading="saving" data-testid="case-card-severity">
							<template v-if="severity">
								<span
									class="size-1.5 shrink-0 rounded-full"
									:style="{ backgroundColor: SEVERITY_TONE[severity] }"
								/>
								<span class="truncate">{{ severity }}</span>
							</template>
							<span v-else class="text-secondary truncate">n/d</span>
							<span
								v-if="!caseEntity.severity"
								class="text-tertiary truncate font-mono text-[11px]"
								title="Follows the most severe linked alert"
							>
								auto
							</span>
						</AlertCardField>
					</CaseSeveritySelect>

					<AlertCardCustomer :customer-code="caseEntity.customer_code" list="cases" />
					<CaseCardAlerts :case-data="caseEntity" @updated="updateCase($event)" />
				</div>

				<div class="case-card-footer bg-secondary">
					<n-button
						quaternary
						size="tiny"
						title="Comments: opens the case on its Comments tab"
						data-testid="case-card-comments"
						@click.stop="openDetails('Comments')"
					>
						<template #icon>
							<Icon :name="CommentsIcon" />
						</template>
						{{ commentsCount }}
						<span class="case-card-word">{{ commentsCount === 1 ? "comment" : "comments" }}</span>
					</n-button>
					<n-button
						quaternary
						size="tiny"
						title="Tasks: opens the case on its Tasks tab"
						data-testid="case-card-tasks"
						@click.stop="openDetails('Tasks')"
					>
						<template #icon>
							<Icon :name="TasksIcon" />
						</template>
						<span class="case-card-word ml-0!">Tasks</span>
					</n-button>
					<n-button
						quaternary
						size="tiny"
						title="Timeline: opens the case on its Timeline tab"
						data-testid="case-card-timeline"
						@click.stop="openDetails('Timeline')"
					>
						<template #icon>
							<Icon :name="TimelineIcon" />
						</template>
						<span class="case-card-word ml-0!">Timeline</span>
					</n-button>

					<span class="grow" />

					<div class="flex items-center gap-1.5">
						<n-dropdown trigger="click" :options="moreOptions" placement="bottom-end" @select="onMore">
							<n-button
								quaternary
								size="tiny"
								aria-label="More actions"
								title="More actions"
								:loading="invoking"
								data-testid="case-card-more"
								@click.stop
							>
								<template #icon>
									<Icon :name="MoreIcon" />
								</template>
							</n-button>
						</n-dropdown>
						<EntityDetailsButton
							size="tiny"
							:route="routeIncidentManagementCases(caseEntity.id)"
							@view="openDetails()"
						/>
					</div>
				</div>
			</div>
		</CardEntity>

		<template v-if="caseEntity && !compact">
			<CaseReportButton v-model:show="showReport" :case-id="caseEntity.id" hide-button />
			<!--
				Distinct from "Invoke customer notification", which fires the LEGACY per-customer Shuffle
				workflow with no channel choice. That one is deliberately untouched; this one targets the
				notification routes.
			-->
			<ManualSendDialog
				v-model:show="showManualSend"
				entity-type="case"
				:entity-id="caseEntity.id"
				:customer-code="caseEntity.customer_code"
			/>
		</template>

		<n-modal
			v-model:show="showDetails"
			:style="{ maxWidth: 'min(850px, 90vw)', minHeight: 'min(482px, 90vh)', overflow: 'hidden' }"
		>
			<n-card
				content-class="flex flex-col p-0!"
				:title="caseNameTruncated"
				closable
				:bordered="false"
				segmented
				role="modal"
				@close="closeDetails()"
			>
				<template #header-extra>
					<ModalPageButton
						:route="caseEntity ? routeIncidentManagementCases(caseEntity.id) : null"
						label="Open the case's page"
						@navigate="closeDetails()"
					/>
				</template>
				<CaseDetails
					v-if="caseEntity"
					v-model:tab="detailsTab"
					:case-data="caseEntity"
					@deleted="emitDelete()"
					@updated="updateCase($event)"
				/>
			</n-card>
		</n-modal>
	</div>
</template>

<script setup lang="ts">
import type { DropdownOption } from "naive-ui"
import type { ApiError } from "@/types/common"
import type { AlertSeverity } from "@/types/incidentManagement/alerts"
import type { Case } from "@/types/incidentManagement/cases"
import _clone from "lodash/cloneDeep"
import _truncate from "lodash/truncate"
import { NButton, NCard, NDropdown, NModal, useDialog, useMessage } from "naive-ui"
import { computed, h, onBeforeMount, onMounted, ref, toRefs } from "vue"
import Api from "@/api"
import Badge from "@/components/common/Badge.vue"
import CardEntity from "@/components/common/cards/CardEntity.vue"
import EntityDetailsButton from "@/components/common/EntityDetailsButton.vue"
import Icon from "@/components/common/Icon.vue"
import ModalPageButton from "@/components/common/ModalPageButton.vue"
import { statusColor, statusLabel } from "@/components/incidentManagement/common/status"
import ManualSendDialog from "@/components/notifications/ManualSendDialog.vue"
import { SEVERITY_TONE } from "@/components/socManagement/utils"
import { useNavigation } from "@/composables/useNavigation"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import { formatDate } from "@/utils/format"
import AlertCardCustomer from "../alerts/card/AlertCardCustomer.vue"
import AlertCardField from "../alerts/card/AlertCardField.vue"
import { statusTone } from "../alerts/card/tone"
import AssigneeIcon from "../common/AssigneeIcon.vue"
import StatusIcon from "../common/StatusIcon.vue"
import CustomerQuestionBadge from "../customerQuestions/CustomerQuestionBadge.vue"
import CaseCardAlerts from "./card/CaseCardAlerts.vue"
import CaseAssignUser from "./CaseAssignUser.vue"
import CaseDetails from "./CaseDetails.vue"
import CaseReportButton from "./CaseReportButton.vue"
import CaseSeveritySelect from "./CaseSeveritySelect.vue"
import CaseStatusSwitch from "./CaseStatusSwitch.vue"
import { handleDeleteCase } from "./utils"

const props = defineProps<{
	caseData?: Case
	caseId?: number
	compact?: boolean
	embedded?: boolean
	detailsOnMounted?: boolean
	highlight?: boolean
}>()
const emit = defineEmits<{
	(e: "opened"): void
	(e: "deleted"): void
	(e: "updated", value: Case): void
}>()

const { caseData, caseId, compact, embedded, detailsOnMounted, highlight } = toRefs(props)

const TimeIcon = "carbon:time"
const CommentsIcon = "carbon:chat"
const TasksIcon = "carbon:task"
const TimelineIcon = "carbon:activity"
const MoreIcon = "carbon:overflow-menu-horizontal"
const ReportIcon = "carbon:report-data"
const NotificationIcon = "ph:bell"
const SendIcon = "carbon:send-alt"
const CopyIcon = "carbon:copy-link"
const DeleteIcon = "carbon:trash-can"
// Most severe first: a case without a severity of its own takes the first its alerts carry.
const SEVERITY_ORDER: AlertSeverity[] = ["Critical", "High", "Medium", "Low", "Informational"]

const showManualSend = ref(false)
const showReport = ref(false)
const invoking = ref(false)

const { routeIncidentManagementCases } = useNavigation()
const dialog = useDialog()
const message = useMessage()
const dFormats = useSettingsStore().dateFormat
const loading = ref(false)
const showDetails = ref(false)
const detailsTab = ref("Overview")
const caseEntity = ref<Case | null>(null)
const caseNameTruncated = computed(() => _truncate(caseEntity.value?.case_name, { length: 50 }))
const commentsCount = computed(() => caseEntity.value?.comments?.length || 0)

/** The case's own severity, else the most severe of its alerts (what the backend follows, #1187). */
const severity = computed<AlertSeverity | null>(() => {
	const entity = caseEntity.value
	if (!entity) return null
	if (entity.severity) return entity.severity
	const carried = new Set((entity.alerts || []).map(a => a.severity).filter(Boolean))
	return SEVERITY_ORDER.find(level => carried.has(level)) ?? null
})

const moreOptions = computed<DropdownOption[]>(() => {
	const invoked = caseEntity.value?.notification_invoked_number || 0
	return [
		{ key: "report", label: "Generate report…", icon: () => h(Icon, { name: ReportIcon }) },
		{
			key: "notify",
			label: `Invoke customer notification${invoked ? ` (${invoked}×)` : ""}`,
			icon: () => h(Icon, { name: NotificationIcon })
		},
		{ key: "send", label: "Send to channel…", icon: () => h(Icon, { name: SendIcon }) },
		{ type: "divider", key: "divider-1" },
		{ key: "copy-link", label: "Copy link", icon: () => h(Icon, { name: CopyIcon }) },
		{ type: "divider", key: "divider-2" },
		{ key: "delete", label: "Delete", icon: () => h(Icon, { name: DeleteIcon }) }
	]
})

function onMore(key: string) {
	if (key === "report") showReport.value = true
	if (key === "notify") invokeNotification()
	if (key === "send") showManualSend.value = true
	if (key === "copy-link") copyLink()
	if (key === "delete") handleDelete()
}

async function copyLink() {
	if (!caseEntity.value) return
	try {
		await navigator.clipboard.writeText(routeIncidentManagementCases(caseEntity.value.id).fullUrl())
		message.success("Link copied")
	} catch {
		message.error("Couldn't copy the link")
	}
}

/** Fires the customer's legacy Shuffle workflow for the case, then reads the case again for its count. */
async function invokeNotification() {
	if (!caseEntity.value) return
	const id = caseEntity.value.id
	invoking.value = true
	try {
		const res = await Api.incidentManagement.cases.createCaseNotification(id)
		if (res.data?.success) {
			message.success(res.data.message || "Case notification created successfully.")
			getCase(id)
		} else {
			message.warning(res.data?.message || "The notification workflow was not executed. Please try again later.")
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
	} finally {
		invoking.value = false
	}
}

function updateCase(updatedCase: Case) {
	caseEntity.value = updatedCase
	emit("updated", updatedCase)
}

function getCase(caseId: number) {
	loading.value = true

	Api.incidentManagement.cases
		.getCase(caseId)
		.then(res => {
			if (res.data.success) {
				caseEntity.value = res.data?.cases?.[0] || null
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
	if (caseEntity.value) {
		handleDeleteCase({
			caseData: caseEntity.value,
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

/** Opens the case in the modal, on a given tab (the footer's buttons open Comments, Tasks and Timeline). */
function openDetails(tab = "Overview") {
	detailsTab.value = tab
	emit("opened")
	showDetails.value = true
}

function closeDetails() {
	showDetails.value = false
}

onBeforeMount(() => {
	if (caseId.value) {
		getCase(caseId.value)
	} else if (caseData.value) {
		caseEntity.value = _clone(caseData.value)
	}
})

onMounted(() => {
	if (detailsOnMounted.value) {
		openDetails()
	}
})
</script>

<style lang="scss" scoped>
.case-card-body {
	// The grid folds to two columns on the card's own width, not the window's (as the alert card does).
	container-type: inline-size;

	.case-card-top {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 10px;
		padding: 12px 16px 0;
		font-family: var(--font-family-mono);
		font-size: 12px;
		color: var(--fg-secondary-color);
	}

	.case-card-time {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		white-space: nowrap;
	}

	.case-card-title {
		margin: 0;
		padding: 10px 16px 14px;
		font-size: 15px;
		font-weight: 600;
		line-height: 1.35;
		color: var(--fg-default-color);
		word-break: break-word;
	}

	.case-card-grid {
		display: grid;
		grid-template-columns: repeat(5, minmax(0, 1fr));
		border-top: 1px solid var(--border-color);

		// Dividers as shadows, as on the alert card: the switches add non-element nodes beside their cells.
		:deep(.alert-card-field) {
			box-shadow:
				1px 0 0 var(--border-color),
				0 1px 0 var(--border-color);
		}
	}

	.case-card-footer {
		display: flex;
		align-items: center;
		gap: 4px;
		padding: 7px 10px 7px 8px;
		border-top: 1px solid var(--border-color);

		.case-card-word {
			margin-left: 4px;
		}
	}

	@container (max-width: 620px) {
		.case-card-grid {
			grid-template-columns: repeat(2, minmax(0, 1fr));

			// Five cells in two columns: the last (Alerts) takes the whole row rather than leaving a hole.
			:deep(.alert-card-field[data-field="alerts"]) {
				grid-column: 1 / -1;
			}
		}

		.case-card-footer .case-card-word {
			display: none;
		}
	}
}
</style>
