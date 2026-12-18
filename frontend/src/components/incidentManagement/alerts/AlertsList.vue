<template>
	<div class="alerts-list @container">
		<div ref="header" class="flex items-center justify-between gap-2">
			<div class="flex items-center gap-2">
				<div class="flex grow gap-2 @7xl:hidden!">
					<n-popover overlap placement="left">
						<template #trigger>
							<div class="bg-default rounded-lg">
								<n-button size="small" class="cursor-help!">
									<template #icon>
										<Icon :name="InfoIcon" />
									</template>
								</n-button>
							</div>
						</template>
						<div class="flex flex-col gap-2">
							<div class="box">
								Total :
								<code>
									<span v-if="totalFiltered === total">{{ total }}</span>
									<span v-else>
										<span>{{ totalFiltered }}</span>
										<span class="opacity-50">/</span>
										<span class="opacity-50">{{ total }}</span>
									</span>
								</code>
							</div>
							<div class="box text-error">
								Open :
								<code>{{ statusOpenTotal }}</code>
							</div>
							<div class="box text-warning">
								In Progress :
								<code>{{ statusInProgressTotal }}</code>
							</div>
							<div class="box text-primary">
								Waiting on customer :
								<code>{{ statusPendingCustomerTotal }}</code>
							</div>
							<div class="box text-success">
								Close :
								<code>{{ statusCloseTotal }}</code>
							</div>
						</div>
					</n-popover>
				</div>
				<div class="hidden grow items-center gap-1 text-sm @7xl:flex">
					<n-button quaternary size="small" @click="filtersRef?.setFilter([{ type: 'status', value: null }])">
						<div class="flex items-center gap-2">
							<span>Total</span>
							<code class="py-1">
								<span v-if="totalFiltered === total">{{ total }}</span>
								<span v-else class="flex gap-1">
									<span>{{ totalFiltered }}</span>
									<span class="opacity-50">/</span>
									<span class="opacity-50">{{ total }}</span>
								</span>
							</code>
						</div>
					</n-button>
					<span>/</span>
					<n-button
						quaternary
						size="small"
						@click="filtersRef?.setFilter([{ type: 'status', value: 'OPEN' }])"
					>
						<div class="flex items-center gap-2">
							<span>Open</span>
							<code class="text-error py-1">{{ statusOpenTotal }}</code>
						</div>
					</n-button>
					<span>/</span>
					<n-button
						quaternary
						size="small"
						@click="filtersRef?.setFilter([{ type: 'status', value: 'IN_PROGRESS' }])"
					>
						<div class="flex items-center gap-2">
							<span>In Progress</span>
							<code class="text-warning py-1">{{ statusInProgressTotal }}</code>
						</div>
					</n-button>
					<span>/</span>
					<n-button
						quaternary
						size="small"
						:title="PENDING_CUSTOMER_HELP"
						@click="filtersRef?.setFilter([{ type: 'status', value: 'PENDING_CUSTOMER' }])"
					>
						<div class="flex items-center gap-2">
							<span>Waiting</span>
							<code class="text-primary py-1">{{ statusPendingCustomerTotal }}</code>
						</div>
					</n-button>
					<span>/</span>
					<n-button
						quaternary
						size="small"
						@click="filtersRef?.setFilter([{ type: 'status', value: 'CLOSED' }])"
					>
						<div class="flex items-center gap-2">
							<span>Close</span>
							<code class="text-success py-1">{{ statusCloseTotal }}</code>
						</div>
					</n-button>
				</div>
				<div class="@5xl:hidden!">
					<n-popover overlap placement="left" display-directive="show">
						<template #trigger>
							<div class="bg-default rounded-lg">
								<n-button size="small">
									<template #icon>
										<Icon :name="MenuIcon" />
									</template>
								</n-button>
							</div>
						</template>
						<div class="flex flex-col gap-2 py-1">
							<n-button size="small" secondary type="error" @click="showDeleteByTitleModal = true">
								<template #icon>
									<Icon :name="TrashIcon" />
								</template>
								Bulk Delete
							</n-button>
							<GenerateIncidentReportButton
								size="small"
								secondary
								default-template="analytics"
								@generated="handleReportGenerated"
							/>
						</div>
					</n-popover>
				</div>

				<div class="hidden items-center gap-2 @5xl:flex!">
					<n-button size="small" secondary type="error" @click="showDeleteByTitleModal = true">
						<template #icon>
							<Icon :name="TrashIcon" />
						</template>
						Bulk Delete
					</n-button>
					<GenerateIncidentReportButton
						size="small"
						secondary
						default-template="analytics"
						@generated="handleReportGenerated"
					/>
				</div>
			</div>

			<div class="flex items-center justify-end gap-2 whitespace-nowrap">
				<n-pagination
					v-model:page="currentPage"
					v-model:page-size="pageSize"
					:page-slot
					:show-size-picker
					:page-sizes
					:item-count="totalFiltered"
					:simple="simpleMode"
				/>
				<n-select
					v-model:value="sort"
					size="small"
					:options="sortOptions"
					:show-checkmark="false"
					class="max-w-24"
					:disabled="loading"
					data-testid="alerts-sort"
				/>

				<n-badge v-if="showFilters" :show="filtered" dot type="success" :offset="[-4, 0]">
					<n-button size="small" secondary @click="showFiltersView = !showFiltersView">
						<template #icon>
							<Icon :name="FilterIcon" />
						</template>
					</n-button>
				</n-badge>
			</div>
		</div>

		<CollapseKeepAlive v-if="showFilters" :show="showFiltersView" embedded arrow="top-right">
			<AlertsFilters
				ref="filtersRef"
				:use-query-string="!preset?.length"
				:preset
				class="p-3"
				@submit="applyFilters"
			/>
		</CollapseKeepAlive>

		<n-collapse-transition
			:show="!!checkedAlerts.length"
			style="position: sticky; top: calc(var(--toolbar-height) - 24px); z-index: 1"
		>
			<n-card content-class="flex flex-wrap items-center gap-3" size="small" class="mt-3 shadow-xl" embedded>
				<n-popover content-class="p-0!">
					<template #trigger>
						<n-button secondary size="small">
							<div class="flex min-w-8 items-center gap-2">
								<span>Selected</span>
								<n-badge
									:value="checkedAlerts.length"
									color="rgba(var(--border-color-rgb) / 0.3)"
									class="font-mono!"
								/>
							</div>
						</n-button>
					</template>
					<template #default>
						<div class="py-4">
							<n-scrollbar trigger="none" class="max-h-150 px-3 [&_.n-scrollbar-container]:rounded-lg">
								<div class="flex max-w-lg flex-col gap-2">
									<AlertItem
										v-for="alert of checkedAlerts"
										:key="alert.id"
										embedded
										compact
										selectable
										checked
										:alert-data="alert"
										@check="toggleCheck(alert)"
										@deleted="deleted(alert)"
										@updated="updateAlert($event)"
									/>
								</div>
							</n-scrollbar>
						</div>
					</template>
					<template #footer>
						<div class="flex flex-wrap items-center justify-between gap-2">
							<div class="flex gap-2">
								<n-button size="small" secondary @click="setALlChecked()">Select current page</n-button>
								<n-tooltip trigger="hover" to="body">
									<template #trigger>
										<n-button
											size="small"
											secondary
											:loading="verifyingChecked"
											@click="verifyChecked()"
										>
											<template #icon>
												<Icon :name="RefreshIcon" />
											</template>
											Refresh
										</n-button>
									</template>
									Reload the selected alerts and drop the ones that no longer exist
								</n-tooltip>
							</div>
							<n-button size="small" secondary @click="resetChecked()">Uncheck all</n-button>
						</div>
					</template>
				</n-popover>

				<!--
					The selection survives every bulk action (#1131): the usual flow is assign,
					then merge, then close, on the same group of alerts. Only "Uncheck all" and
					deletion clear it. The buttons patch the rows they changed through `updated`,
					and report the ids they could not touch through `done`, so the selection is
					kept current rather than merely kept.
				-->
				<AlertBulkStatusButton
					:alerts="checkedAlerts"
					size="small"
					@updated="updateAlert"
					@done="verifyChecked($event)"
				/>

				<AlertBulkAssignButton
					v-if="canAssign"
					:alerts="checkedAlerts"
					size="small"
					@updated="updateAlert"
					@done="verifyChecked($event)"
				/>

				<AlertMergeCaseButton
					v-if="checkedNoLinkedAlerts.length"
					:alerts="checkedNoLinkedAlerts"
					size="small"
					@updated="updateAlert"
				/>

				<n-popconfirm to="body" @positive-click="deleteAlerts()">
					<template #trigger>
						<n-button size="small" type="error" secondary :loading="deleting">
							<template #icon>
								<Icon :name="TrashIcon" />
							</template>
							Delete
						</n-button>
					</template>
					Are you sure you want to delete selected Alerts?
				</n-popconfirm>
			</n-card>
		</n-collapse-transition>

		<n-modal
			v-model:show="showDeleteByTitleModal"
			preset="dialog"
			title="Delete Alerts by Title"
			:positive-text="deletingByTitle ? 'Deleting...' : 'Delete'"
			negative-text="Cancel"
			:positive-button-props="{ disabled: !titleFilterInput || deletingByTitle }"
			@positive-click="deleteAlertsByTitle"
		>
			<div class="flex flex-col gap-4">
				<p class="text-sm opacity-70">
					Delete all alerts matching a title filter. This will perform a partial, case-insensitive match.
				</p>
				<n-input
					v-model:value="titleFilterInput"
					placeholder="e.g., 'File' to match 'File added to the system.'"
					:disabled="deletingByTitle"
					@keyup.enter="titleFilterInput && deleteAlertsByTitle()"
				>
					<template #prefix>
						<Icon :name="FilterIcon" />
					</template>
				</n-input>
				<n-alert v-if="titleFilterInput" type="warning" :bordered="false">
					This will delete all alerts with titles containing "{{ titleFilterInput }}".
					<br />
					<strong>This action cannot be undone.</strong>
				</n-alert>
			</div>
		</n-modal>

		<n-modal
			v-model:show="showReportGeneratedModal"
			preset="card"
			title="Report generated"
			class="max-w-120!"
			closable
		>
			<p class="text-secondary text-sm">
				The incident report
				<span v-if="generatedReport?.reportName" class="text-default font-medium">
					"{{ generatedReport.reportName }}"
				</span>
				has been queued for generation. You can track progress in the customer reports list.
			</p>
			<template #footer>
				<div class="flex flex-wrap justify-end gap-2">
					<n-button @click="showReportGeneratedModal = false">Close</n-button>
					<n-button type="primary" @click="goToReportsList">Go to reports list</n-button>
				</div>
			</template>
		</n-modal>

		<n-spin :show="loading">
			<div class="my-3 flex min-h-52 flex-col gap-2">
				<template v-if="alertsList.length">
					<AlertItem
						v-for="alert of alertsList"
						:key="alert.id"
						selectable
						:checked="isChecked(alert)"
						:alert-data="alert"
						:highlight="highlight === alert.id.toString()"
						:details-on-mounted="highlight === alert.id.toString() && !highlightedItemOpened"
						class="item-appear item-appear-bottom item-appear-005"
						@check="toggleCheck(alert)"
						@opened="highlightedItemOpened = true"
						@deleted="deleted(alert)"
						@updated="updateAlert($event)"
					/>
				</template>
				<template v-else>
					<n-empty v-if="!loading" description="No items found" class="h-48 justify-center" />
				</template>
			</div>
		</n-spin>
		<div class="footer flex justify-end">
			<n-pagination
				v-if="alertsList.length > 3"
				v-model:page="currentPage"
				:page-size
				:item-count="totalFiltered"
				:page-slot="6"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { AlertsListFilter } from "./types.d"
import type { AlertsQuery, AlertsSort } from "@/api/endpoints/incidentManagement/alerts"
import type { ApiError } from "@/types/common"
import type { Alert } from "@/types/incidentManagement/alerts"
import type { Case } from "@/types/incidentManagement/cases"
import type { IncidentReportGeneratedPayload } from "@/types/incidentReports"
import { useResizeObserver, useStorage } from "@vueuse/core"
import axios from "axios"
import _orderBy from "lodash/orderBy"
import {
	NAlert,
	NBadge,
	NButton,
	NCard,
	NCollapseTransition,
	NEmpty,
	NInput,
	NModal,
	NPagination,
	NPopconfirm,
	NPopover,
	NScrollbar,
	NSelect,
	NSpin,
	NTooltip,
	useMessage
} from "naive-ui"
import { computed, defineAsyncComponent, nextTick, onBeforeMount, onBeforeUnmount, provide, ref, watch } from "vue"
import Api from "@/api"
import CollapseKeepAlive from "@/components/common/CollapseKeepAlive.vue"
import Icon from "@/components/common/Icon.vue"
import GenerateIncidentReportButton from "@/components/customers/reporting/GenerateIncidentReportButton.vue"
import { PENDING_CUSTOMER_HELP } from "@/components/incidentManagement/common/status"
import { useNavigation } from "@/composables/useNavigation"
import { useAuthStore } from "@/stores/auth"
import { AuthUserRole } from "@/types/auth"
import { getApiErrorMessage } from "@/utils"
import AlertItem from "./AlertItem.vue"
import AlertsFilters from "./AlertsFilters.vue"
import { ALERTS_FILTER_BY_CUSTOMER } from "./card/customer"

const {
	highlight,
	preset,
	showFilters = true
} = defineProps<{
	highlight?: string | null
	preset?: AlertsListFilter[]
	showFilters?: boolean
}>()

const AlertMergeCaseButton = defineAsyncComponent(() => import("./AlertMergeCaseButton.vue"))
const AlertBulkStatusButton = defineAsyncComponent(() => import("./AlertBulkStatusButton.vue"))
const AlertBulkAssignButton = defineAsyncComponent(() => import("./AlertBulkAssignButton.vue"))

const FilterIcon = "carbon:filter-edit"
const RefreshIcon = "carbon:renew"
const TrashIcon = "carbon:trash-can"
const MenuIcon = "carbon:overflow-menu-horizontal"
const InfoIcon = "carbon:information"

const { routeCustomer } = useNavigation()

/**
 * Pagination is remote, so a checked alert is not necessarily in `alertsList` — the
 * selection therefore holds full snapshots (the popover renders them as items) rather
 * than ids. Snapshots go stale in three ways, each handled explicitly: an edit
 * (`updateAlert` patches both lists), a page fetch (`syncCheckedWith` refreshes the
 * ones that came back), and a deletion (removed on delete here, or pruned by
 * `verifyChecked` when it finds the row is gone).
 */
const checkedAlerts = ref<Alert[]>([])
const checkedNoLinkedAlerts = computed(() => checkedAlerts.value.filter(alert => !alert.linked_cases.length))
const verifyingChecked = ref(false)
const message = useMessage()
const loading = ref(false)
const deleting = ref(false)
const deletingByTitle = ref(false)
const showDeleteByTitleModal = ref(false)
const titleFilterInput = ref("")
const showReportGeneratedModal = ref(false)
const generatedReport = ref<IncidentReportGeneratedPayload | null>(null)
const showFiltersView = useStorage<boolean>("incident-management-alerts-list-filters-view-state", false, localStorage)
const alertsList = ref<Alert[]>([])
const availableUsers = ref<string[]>([])
const linkableCases = ref<Case[]>([])
let abortController: AbortController | null = null

const currentPage = ref(1)
const simpleMode = ref(false)
const showSizePicker = ref(true)
const pageSizes = [10, 25, 50, 100]
const pageSize = ref(pageSizes[1])
const header = ref()
const pageSlot = ref(8)
const sort = defineModel<AlertsSort>("sort", { default: "desc" })
// Priority: P1 first, newest first within each (#1412). Newest first stays the default.
const sortOptions: { label: string; value: AlertsSort }[] = [
	{ label: "Desc", value: "desc" },
	{ label: "Asc", value: "asc" },
	{ label: "Priority", value: "priority" }
]

const totalFiltered = ref(0)
const total = ref(0)
const statusOpenTotal = ref(0)
const statusInProgressTotal = ref(0)
const statusPendingCustomerTotal = ref(0)
const statusCloseTotal = ref(0)

const filtersRef = ref<{ setFilter: (payload: AlertsListFilter[]) => void } | null>(null)
const filters = ref<AlertsListFilter[]>([])

const filtered = computed<boolean>(() => {
	return !!filters.value.length
})

const highlightedItemFound = ref(!highlight)
const highlightedItemOpened = ref(!highlight)

watch([currentPage, sort], () => {
	getData()
})

watch(pageSize, () => {
	if (currentPage.value === 1) {
		getData()
	} else {
		currentPage.value = 1
	}
})

watch(
	alertsList,
	() => {
		if (
			alertsList.value.length &&
			!alertsList.value.some(o => o.id.toString() === highlight) &&
			currentPage.value < totalFiltered.value &&
			!highlightedItemFound.value
		) {
			nextTick(() => {
				currentPage.value++
			})
		}

		if (alertsList.value.some(o => o.id.toString() === highlight)) {
			highlightedItemFound.value = true
		}
	},
	{ immediate: true }
)

const authStore = useAuthStore()

// Bulk assign is admin|analyst server-side, matching the single-alert route, so a
// customer_user gets no control rather than a 403 on press. Bulk status is not gated:
// that route admits customer_user, as its single-alert counterpart does.
const canAssign = computed(() => authStore.userRole !== AuthUserRole.CustomerUser)

provide("assignable-users", availableUsers)

provide("linkable-cases", linkableCases)

// A card's customer popover narrows this list to its customer, in place.
provide(ALERTS_FILTER_BY_CUSTOMER, (code: string) => filtersRef.value?.setFilter([{ type: "customerCode", value: [code] }]))

// Every filter change (status counters, filters panel, global customer filter) restarts the
// list from the first page, otherwise a narrower result set leaves the user on a page that no
// longer exists. Moving the page lets the `currentPage` watcher fetch, avoiding a double request.
function applyFilters(newFilters: AlertsListFilter[]) {
	filters.value = newFilters

	if (currentPage.value === 1) {
		getData()
	} else {
		currentPage.value = 1
	}
}

function updateAlert(updatedAlert: Alert) {
	const alertIndex = alertsList.value.findIndex(o => o.id === updatedAlert.id)
	if (alertIndex !== -1) {
		alertsList.value[alertIndex] = updatedAlert
	}

	const checkedIndex = checkedAlerts.value.findIndex(o => o.id === updatedAlert.id)
	if (checkedIndex !== -1) {
		checkedAlerts.value[checkedIndex] = updatedAlert
	}
}

/** Refresh the snapshots of checked alerts that appear in a freshly fetched page. */
function syncCheckedWith(alerts: Alert[]) {
	if (!checkedAlerts.value.length) return

	const fresh = new Map(alerts.map(alert => [alert.id, alert]))
	checkedAlerts.value = checkedAlerts.value.map(alert => fresh.get(alert.id) ?? alert)
}

/**
 * Re-read checked alerts from the server: refresh the snapshot of those that still
 * exist and drop the ones that do not. With no `ids` the whole selection is verified
 * (the popover's Refresh button); bulk actions pass only the ids they could not update,
 * which is normally none — a deleted alert is the usual reason for a skip.
 */
async function verifyChecked(ids?: number[]) {
	const targets = ids ? checkedAlerts.value.filter(alert => ids.includes(alert.id)) : [...checkedAlerts.value]
	if (!targets.length) return

	verifyingChecked.value = true
	const goneIds: number[] = []

	// Bounded fan-out: one request per alert, a handful at a time.
	const CHUNK = 8
	for (let i = 0; i < targets.length; i += CHUNK) {
		await Promise.all(
			targets.slice(i, i + CHUNK).map(alert =>
				Api.incidentManagement.alerts
					.getAlert(alert.id)
					.then(res => {
						const fresh = res.data.success ? res.data.alerts?.[0] : undefined
						if (fresh) {
							updateAlert(fresh)
						} else {
							goneIds.push(alert.id)
						}
					})
					.catch((err: ApiError) => {
						// Only a definite "not found" removes an alert from the selection: a
						// transient failure must not silently shrink what the analyst picked.
						if (err?.response?.status === 404) {
							goneIds.push(alert.id)
						}
					})
			)
		)
	}

	if (goneIds.length) {
		checkedAlerts.value = checkedAlerts.value.filter(alert => !goneIds.includes(alert.id))
		message.info(`${goneIds.length} selected alert(s) no longer exist and were removed from the selection.`)
	}

	verifyingChecked.value = false
}

function isChecked(alert: Alert) {
	return checkedAlerts.value.some(o => o.id === alert.id)
}

function toggleCheck(alert: Alert) {
	const alertIndex = checkedAlerts.value.findIndex(o => o.id === alert.id)

	if (checkedAlerts.value.some(o => o.id === alert.id)) {
		checkedAlerts.value.splice(alertIndex, 1)
	} else {
		checkedAlerts.value.push(alert)
	}
}

function resetChecked() {
	checkedAlerts.value = []
}

function setALlChecked() {
	for (const alert of alertsList.value) {
		if (!isChecked(alert)) {
			toggleCheck(alert)
		}
	}
}

function removeChecked(alert: Alert) {
	const alertIndex = checkedAlerts.value.findIndex(o => o.id === alert.id)

	if (checkedAlerts.value.some(o => o.id === alert.id)) {
		checkedAlerts.value.splice(alertIndex, 1)
	}
}

function deleted(alert: Alert) {
	removeChecked(alert)
	getData()
}

function getData() {
	abortController?.abort()
	abortController = new AbortController()

	loading.value = true

	const query: Partial<AlertsQuery> = {
		page: currentPage.value,
		pageSize: pageSize.value,
		sort: sort.value
	}

	if (filtered.value) {
		query.filters = filters.value
	}

	Api.incidentManagement.alerts
		.getAlertsList(query, abortController.signal)
		.then(res => {
			if (res.data.success) {
				alertsList.value = res.data?.alerts || []
				syncCheckedWith(alertsList.value)
				total.value = res.data.total || 0
				totalFiltered.value = res.data.total_filtered ?? total.value ?? 0
				statusCloseTotal.value = res.data.closed || 0
				statusInProgressTotal.value = res.data.in_progress || 0
				statusPendingCustomerTotal.value = res.data.pending_customer || 0
				statusOpenTotal.value = res.data.open || 0
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
			loading.value = false
		})
		.catch(err => {
			if (!axios.isCancel(err)) {
				alertsList.value = []

				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
				loading.value = false
			}
		})
}

function getAvailableUsers() {
	Api.incidentManagement.alerts
		.getAvailableUsers()
		.then(res => {
			if (res.data.success) {
				availableUsers.value = res.data?.available_users || []
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
}

function getCases() {
	Api.incidentManagement.cases
		.getCasesList({ page: 1, pageSize: 9999 })
		.then(res => {
			if (res.data.success) {
				linkableCases.value = _orderBy(res.data?.cases || [], ["id"], ["desc"])
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
}

function deleteAlerts() {
	deleting.value = true

	Api.incidentManagement.alerts
		.deleteAlerts(checkedAlerts.value.map(o => o.id))
		.then(res => {
			if (res.data.success) {
				if (res.data.deleted_alert_ids.length) {
					const deletedIds = new Set(res.data.deleted_alert_ids)
					checkedAlerts.value = checkedAlerts.value.filter(alert => !deletedIds.has(alert.id))

					if (res.data.not_deleted_alert_ids.length) {
						message.warning("Some alerts could not be deleted.")
					} else {
						message.success(res.data?.message || "Alerts deleted successfully.")
					}
				} else {
					message.warning("The selected alerts could not be deleted")
				}

				getData()
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			deleting.value = false
		})
}

function handleReportGenerated(payload: IncidentReportGeneratedPayload) {
	generatedReport.value = payload
	showReportGeneratedModal.value = true
}

function goToReportsList() {
	if (!generatedReport.value) return
	showReportGeneratedModal.value = false
	routeCustomer({ code: generatedReport.value.customerCode, tab: "Reporting" }).navigate()
}

function deleteAlertsByTitle() {
	if (!titleFilterInput.value) return

	deletingByTitle.value = true

	Api.incidentManagement.alerts
		.deleteAlertsByTitle(titleFilterInput.value)
		.then(res => {
			if (res.data.success) {
				const deletedCount = res.data.deleted_alert_ids.length
				const skippedCount = res.data.not_deleted_alert_ids.length

				if (deletedCount > 0) {
					if (skippedCount > 0) {
						message.warning(
							`Deleted ${deletedCount} alert(s). ${skippedCount} alert(s) were skipped (linked to cases).`
						)
					} else {
						message.success(`Successfully deleted ${deletedCount} alert(s).`)
					}

					// Clear any checked alerts that were deleted
					checkedAlerts.value = checkedAlerts.value.filter(
						alert => !res.data.deleted_alert_ids.includes(alert.id)
					)

					// Refresh the list
					getData()
				} else {
					message.info("No alerts were deleted. They may be linked to cases or not found.")
				}

				// Close modal and reset input
				showDeleteByTitleModal.value = false
				titleFilterInput.value = ""
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			deletingByTitle.value = false
		})
}

useResizeObserver(header, entries => {
	const entry = entries[0]
	if (!entry) return

	const { width } = entry.contentRect

	pageSlot.value = width < 700 ? 5 : 8
	simpleMode.value = width < 550
})

onBeforeMount(() => {
	if (!showFilters && preset?.length) {
		filters.value = preset
	}

	getData()
	getAvailableUsers()
	getCases()
})

// Cancel anything still in flight when this component goes away: without it the
// request outlives the view — the backend keeps working for a page nobody is
// looking at, and the response resolves into a destroyed scope (#1072).
onBeforeUnmount(() => {
	abortController?.abort()
})
</script>
