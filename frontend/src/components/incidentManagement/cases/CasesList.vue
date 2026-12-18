<template>
	<div class="flex flex-col gap-2">
		<div ref="header" class="flex flex-wrap items-center justify-end gap-2">
			<div class="info flex grow gap-2">
				<n-popover overlap placement="left" to="body">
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
							<code>{{ total }}</code>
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

				<n-popover v-if="showMobileMenu" overlap placement="left" display-directive="show">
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
						<CasesExport show-icon size="small" />
						<CaseCreationButton show-icon size="small" @submitted="getData()" />
						<GenerateIncidentReportButton
							size="small"
							secondary
							default-template="operational"
							@generated="handleReportGenerated"
						/>
					</div>
				</n-popover>

				<CasesExport v-if="!showMobileMenu" :show-icon="caseExportButtonShowIcon" size="small" />

				<CaseCreationButton
					v-if="!showMobileMenu"
					:show-icon="caseCreationButtonShowIcon"
					size="small"
					@submitted="getData()"
				/>

				<GenerateIncidentReportButton
					v-if="!showMobileMenu"
					size="small"
					secondary
					default-template="operational"
					@generated="handleReportGenerated"
				/>
			</div>
			<n-pagination
				v-model:page="currentPage"
				v-model:page-size="pageSize"
				:page-slot
				:show-size-picker
				:page-sizes
				:item-count="total"
				:simple="simpleMode"
			/>
			<n-select
				v-model:value="sort"
				size="small"
				:options="sortOptions"
				:show-checkmark="false"
				class="max-w-20"
				:disabled="loading"
			/>
			<n-popover v-if="!hideFilters" :show="showFilters" trigger="manual" overlap placement="right" class="px-0!">
				<template #trigger>
					<div class="bg-default rounded-lg">
						<n-badge :show="filtered" dot type="success" :offset="[-4, 0]">
							<n-button size="small" @click="showFilters = true">
								<template #icon>
									<Icon :name="FilterIcon" />
								</template>
							</n-button>
						</n-badge>
					</div>
				</template>
				<div class="flex flex-col gap-2 py-1">
					<div class="px-3">
						<n-input-group>
							<n-select
								v-model:value="filters.type"
								:options="typeOptions"
								placeholder="Filter by..."
								clearable
								class="w-40!"
							/>

							<n-select
								v-if="filters.type === 'status'"
								v-model:value="filters.value"
								:options="statusOptions"
								placeholder="Value..."
								:disabled="!filters.type"
								clearable
								class="w-56!"
							/>
							<n-select
								v-else-if="filters.type === 'assignedTo'"
								v-model:value="filters.value"
								:options="usersOptions"
								placeholder="Value..."
								:disabled="!filters.type"
								clearable
								filterable
								class="w-56!"
							/>
							<n-select
								v-else-if="filters.type === 'customerCode'"
								v-model:value="filters.value"
								:options="customersOptions"
								placeholder="Value..."
								:disabled="!filters.type"
								clearable
								filterable
								class="w-56!"
							/>
							<n-input
								v-else
								v-model:value="filters.value"
								placeholder="Value..."
								:disabled="!filters.type"
								clearable
								class="w-56!"
							/>
						</n-input-group>
					</div>
					<div class="flex justify-between gap-2 px-3">
						<div class="flex justify-start gap-2">
							<n-button size="small" quaternary @click="showFilters = false">Close</n-button>
						</div>
						<div class="flex justify-end gap-2">
							<n-button size="small" secondary @click="resetFilters()">Reset</n-button>
							<n-button size="small" type="primary" secondary :loading @click="applyFilters()">
								Submit
							</n-button>
						</div>
					</div>
				</div>
			</n-popover>
		</div>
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
				<template v-if="casesList.length">
					<CaseItem
						v-for="item of casesList"
						:key="item.id"
						:case-data="item"
						:highlight="highlight === item.id.toString()"
						:details-on-mounted="highlight === item.id.toString() && !highlightedItemOpened"
						class="item-appear item-appear-bottom item-appear-005"
						@opened="highlightedItemOpened = true"
						@deleted="getData()"
						@updated="updateCase($event)"
					/>
				</template>
				<template v-else>
					<n-empty v-if="!loading" description="No items found" class="h-48 justify-center" />
				</template>
			</div>
		</n-spin>
		<div class="footer flex justify-end">
			<n-pagination
				v-if="casesList.length > 3"
				v-model:page="currentPage"
				:page-size
				:item-count="total"
				:page-slot="6"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { CasesFilter, CasesFilterTypes } from "@/api/endpoints/incidentManagement/cases"
import type { ApiError } from "@/types/common"
import type { Customer } from "@/types/customers"
import type { Case, CaseStatus } from "@/types/incidentManagement/cases"
import type { IncidentReportGeneratedPayload } from "@/types/incidentReports"
import { useResizeObserver } from "@vueuse/core"
import axios from "axios"
import _cloneDeep from "lodash/cloneDeep"
import {
	NBadge,
	NButton,
	NEmpty,
	NInput,
	NInputGroup,
	NModal,
	NPagination,
	NPopover,
	NSelect,
	NSpin,
	useMessage
} from "naive-ui"
import { computed, nextTick, onBeforeMount, onBeforeUnmount, provide, ref, toRefs, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import GenerateIncidentReportButton from "@/components/customers/reporting/GenerateIncidentReportButton.vue"
import { STATUS_OPTIONS } from "@/components/incidentManagement/common/status"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter.ts"
import { useNavigation } from "@/composables/useNavigation"
import { getApiErrorMessage } from "@/utils"
import { CASES_FILTER_BY_CUSTOMER } from "../alerts/card/customer"
import CaseCreationButton from "./CaseCreationButton.vue"
import CaseItem from "./CaseItem.vue"
import CasesExport from "./CasesExport.vue"

export interface CasesListFilter {
	type: CasesFilterTypes
	value: string | CaseStatus
}

const props = defineProps<{ highlight?: string | null; preset?: CasesListFilter; hideFilters?: boolean }>()
const { highlight, preset, hideFilters } = toRefs(props)

const message = useMessage()
const { globalCustomerCode, onGlobalCustomerFilterChange } = useGlobalCustomerFilter()
const { routeCustomer } = useNavigation()
const loading = ref(false)
const showFilters = ref(false)
const showReportGeneratedModal = ref(false)
const generatedReport = ref<IncidentReportGeneratedPayload | null>(null)
const casesList = ref<Case[]>([])
const availableUsers = ref<string[]>([])
const customersList = ref<Customer[]>([])

const currentPage = ref(1)
const simpleMode = ref(false)
const caseCreationButtonShowIcon = ref(false)
const caseExportButtonShowIcon = ref(false)
const showMobileMenu = ref(false)
const showSizePicker = ref(true)
const pageSizes = [10, 25, 50, 100]
const pageSize = ref(pageSizes[1])
const header = ref()
const pageSlot = ref(8)
const sort = ref<"asc" | "desc">("desc")
const sortOptions = [
	{ label: "Desc", value: "desc" },
	{ label: "Asc", value: "asc" }
]

const total = ref(0)
const statusOpenTotal = ref(0)
const statusInProgressTotal = ref(0)
const statusPendingCustomerTotal = ref(0)
const statusCloseTotal = ref(0)

const FilterIcon = "carbon:filter-edit"
const MenuIcon = "carbon:overflow-menu-horizontal"
const InfoIcon = "carbon:information"

const filters = ref<Partial<CasesListFilter>>({})
const lastFilters = ref<Partial<CasesListFilter>>({})

const filtered = computed<boolean>(() => {
	return !!filters.value.type && !!filters.value.value
})

const typeOptions: { label: string; value: CasesFilterTypes }[] = [
	{ label: "Status", value: "status" },
	{ label: "Assigned To", value: "assignedTo" },
	{ label: "Hostname", value: "hostname" },
	{ label: "Customer Code", value: "customerCode" }
]

const statusOptions = [...STATUS_OPTIONS]

const usersOptions = computed(() => availableUsers.value.map(o => ({ label: o, value: o })))
const customersOptions = computed(() =>
	customersList.value.map(o => ({ label: `#${o.customer_code} - ${o.customer_name}`, value: o.customer_code }))
)

const highlightedItemFound = ref(!highlight.value)
const highlightedItemOpened = ref(!highlight.value)

let abortController: AbortController | null = null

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

watch(showFilters, val => {
	if (!val) {
		filters.value = _cloneDeep(lastFilters.value)
	}
})

watch(
	() => filters.value.type,
	() => {
		if (!preset.value) {
			filters.value.value = undefined
		}
	}
)

watch(
	casesList,
	() => {
		if (
			casesList.value.length &&
			!casesList.value.some(o => o.id.toString() === highlight.value) &&
			currentPage.value < Math.ceil(total.value / pageSize.value) &&
			!highlightedItemFound.value
		) {
			nextTick(() => {
				currentPage.value++
			})
		}

		if (casesList.value.some(o => o.id.toString() === highlight.value)) {
			highlightedItemFound.value = true
		}
	},
	{ immediate: true }
)

provide("assignable-users", availableUsers)
provide("customers-list", customersList)
// A case card's customer shortcut filters this list in place (the list reads no filter from its URL).
provide(CASES_FILTER_BY_CUSTOMER, (code: string) => syncGlobalCustomerCodeFilter([code]))

// Every filter change (filters panel, reset, global customer filter) restarts the list from
// the first page, otherwise a narrower result set leaves the user on a page that no longer
// exists. Moving the page lets the `currentPage` watcher fetch, avoiding a double request.
function applyFilters() {
	if (currentPage.value === 1) {
		getData()
	} else {
		currentPage.value = 1
	}
}

function resetFilters() {
	filters.value.type = undefined
	showFilters.value = false
	applyFilters()
}

// Unlike the other lists this one holds a single {type, value} filter, so it can't reuse a
// setFilter() upsert. Type is assigned first because the `filters.value.type` watcher wipes
// the value.
function syncGlobalCustomerCodeFilter(codes: string[]) {
	const code = codes[0] || null

	if (!code) {
		if (filters.value.type === "customerCode") {
			filters.value.type = undefined
			filters.value.value = undefined
			applyFilters()
		}
		return
	}

	if (filters.value.type === "customerCode" && filters.value.value === code) {
		return
	}

	filters.value.type = "customerCode"

	nextTick(() => {
		filters.value.value = code
		applyFilters()
	})
}

// A preset locks the list to a fixed scope (embedded usages) — never live-sync those.
if (!preset.value) {
	onGlobalCustomerFilterChange(syncGlobalCustomerCodeFilter)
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

function updateCase(updatedCase: Case) {
	const caseIndex = casesList.value.findIndex(o => o.id === updatedCase.id)
	if (caseIndex !== -1) {
		casesList.value[caseIndex] = updatedCase
	}
}

function getData() {
	abortController?.abort()
	abortController = new AbortController()

	showFilters.value = false
	loading.value = true

	lastFilters.value = _cloneDeep(filters.value)

	let query: CasesFilter | undefined
	if (filtered.value) {
		// @ts-expect-error filters properties infer are ignored
		query = { [filters.value.type]: filters.value.value }
	}

	Api.incidentManagement.cases
		.getCasesList(
			{
				...(query || {}),
				page: currentPage.value,
				pageSize: pageSize.value,
				order: sort.value
			},
			abortController.signal
		)
		.then(res => {
			loading.value = false

			if (res.data.success) {
				casesList.value = res.data?.cases || []
				total.value = res.data.total || 0
				statusOpenTotal.value = res.data.open || 0
				statusInProgressTotal.value = res.data.in_progress || 0
				statusPendingCustomerTotal.value = res.data.pending_customer || 0
				statusCloseTotal.value = res.data.closed || 0
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			if (!axios.isCancel(err)) {
				casesList.value = []
				loading.value = false
				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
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

function getCustomers() {
	return Api.customers
		.getCustomers({})
		.then(res => {
			if (res.data.success) {
				customersList.value = res.data?.customers || []
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
}

useResizeObserver(header, entries => {
	const entry = entries[0]
	if (!entry) return

	const { width } = entry.contentRect

	pageSlot.value = width < 700 ? 5 : 8
	simpleMode.value = width < 550
	caseCreationButtonShowIcon.value = width >= 580
	caseExportButtonShowIcon.value = width >= 580
	showMobileMenu.value = width <= 900
})

onBeforeMount(() => {
	if (preset.value?.type && preset.value.value) {
		filters.value.type = preset.value.type

		nextTick(() => {
			if (preset.value?.value) {
				filters.value.value = preset.value.value
				getData()
			}
		})
	}

	getData()
	getAvailableUsers()
	getCustomers().then(() => {
		const customerCode = globalCustomerCode.value || customersList.value?.[0]?.customer_code || null

		if ((!filters.value.type || (filters.value.type === "customerCode" && !filters.value.value)) && customerCode) {
			filters.value.type = "customerCode"

			nextTick(() => {
				filters.value.value = customerCode

				getData()
			})
		}
	})
})

// Cancel anything still in flight when this component goes away: without it the
// request outlives the view — the backend keeps working for a page nobody is
// looking at, and the response resolves into a destroyed scope (#1072).
onBeforeUnmount(() => {
	abortController?.abort()
})
</script>
