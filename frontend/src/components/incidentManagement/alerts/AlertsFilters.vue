<template>
	<div class="alerts-filters flex flex-wrap gap-3">
		<div v-for="filter of filters" :key="filter.type">
			<n-input-group v-if="filter.type === 'status'">
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					size="small"
					:options="statusOptions"
					placeholder="Select..."
					multiple
					clearable
					:max-tag-count="2"
					class="min-w-48!"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'verdict'">
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					size="small"
					:options="verdictOptions"
					placeholder="Select..."
					class="w-40!"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'verdictReason'">
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					size="small"
					:options="falsePositiveReasonOptions"
					placeholder="Select..."
					class="w-56!"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'severity'">
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					size="small"
					:options="severityOptions"
					:render-label="renderSeverityLabel"
					placeholder="Select..."
					multiple
					clearable
					:max-tag-count="2"
					class="min-w-48!"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'priority'">
				<n-input-group-label size="small" :title="PRIORITY_HELP">
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					size="small"
					:options="priorityOptions"
					:render-label="renderPriorityLabel"
					placeholder="Select..."
					multiple
					clearable
					:max-tag-count="3"
					class="min-w-48!"
					data-testid="alerts-filter-priority"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'opened'">
				<n-input-group-label size="small" :title="OPENED_HELP">
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-date-picker
					:formatted-value="openedDays(filter.value)"
					type="daterange"
					value-format="yyyy-MM-dd"
					size="small"
					clearable
					class="w-64!"
					@update:formatted-value="filter.value = $event"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'escalated' || filter.type === 'linkedToCase'">
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					size="small"
					:options="yesNoOptions"
					placeholder="Select..."
					class="w-24!"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'assignedTo'">
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					:options="usersOptions"
					placeholder="Select..."
					size="small"
					filterable
					class="w-40!"
					:loading="loadingAvailableUsers"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'customerCode'">
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					:options="customersOptions"
					placeholder="Select..."
					size="small"
					multiple
					filterable
					clearable
					:max-tag-count="2"
					class="min-w-56!"
					:loading="loadingCustomers"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'source'">
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					:options="sourcesOptions"
					placeholder="Select..."
					size="small"
					filterable
					class="w-44!"
					:loading="loadingConfiguredSources"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'tag'">
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					filterable
					multiple
					tag
					size="small"
					autosize
					placeholder="Input, press enter to create"
					:show-arrow="false"
					:show="false"
					class="min-w-64!"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group
				v-if="filter.type === 'title' && (typeof filter.value === 'string' || filter.value === null)"
			>
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-input v-model:value="filter.value" autosize placeholder="Input..." size="small" class="min-w-40!" />
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group
				v-if="filter.type === 'assetName' && (typeof filter.value === 'string' || filter.value === null)"
			>
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-input v-model:value="filter.value" autosize placeholder="Input..." size="small" class="min-w-40!" />
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group
				v-if="filter.type === 'iocValue' && (typeof filter.value === 'string' || filter.value === null)"
			>
				<n-input-group-label size="small">{{ getFilterLabel(filter.type) }}</n-input-group-label>
				<n-input v-model:value="filter.value" autosize placeholder="Input..." size="small" class="min-w-40!" />
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>
		</div>

		<n-dropdown
			v-if="availableFilters.length"
			placement="bottom-start"
			trigger="click"
			:options="availableFilters"
			@select="addFilter"
		>
			<n-button size="small" dashed @click="load()">
				<template #icon>
					<Icon :name="AddIcon" />
				</template>
				<span v-if="!filters.length">Add filter</span>
			</n-button>
		</n-dropdown>

		<n-button v-if="filters.length && isDirty" size="small" secondary type="primary" @click="submit()">
			Submit
		</n-button>

		<n-button v-if="filters.length" size="small" quaternary @click="reset()">Reset</n-button>
	</div>
</template>

<script setup lang="ts">
import type { SelectOption } from "naive-ui"
import type { Ref } from "vue"
import type { AlertsListFilter } from "./types.d"
import type { AlertsFilterTypes, AlertsListFilterValue } from "@/api/endpoints/incidentManagement/alerts"
import type { ApiError } from "@/types/common"
import type { Customer } from "@/types/customers"
import type {
	AlertPriority,
	AlertSeverity,
	AlertStatus,
	AlertVerdictFilter,
	FalsePositiveReason
} from "@/types/incidentManagement/alerts"
import type { SourceName } from "@/types/incidentManagement/sources"
import _castArray from "lodash/castArray"
import _cloneDeep from "lodash/cloneDeep"
import _isEqual from "lodash/isEqual"
import { NButton, NDatePicker, NDropdown, NInput, NInputGroup, NInputGroupLabel, NSelect, useMessage } from "naive-ui"
import { computed, h, inject, onBeforeMount, ref } from "vue"
import { useRoute, useRouter } from "vue-router"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { STATUS_OPTIONS, STATUS_ORDER } from "@/components/incidentManagement/common/status"
import SeverityTag from "@/components/socManagement/ui/SeverityTag.vue"
import { SEVERITIES } from "@/components/socManagement/utils"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter"
import { getApiErrorMessage } from "@/utils"
import { PRIORITIES, PRIORITY_HELP } from "./priority"
import PriorityTag from "./PriorityTag.vue"
import { ASSIGNEE_UNASSIGNED, falsePositiveReasonLabel, isDay } from "./utils"

const { useQueryString, preset } = defineProps<{ useQueryString?: boolean; preset?: AlertsListFilter[] }>()

const emit = defineEmits<{
	(e: "submit", value: AlertsListFilter[]): void
}>()

const AddIcon = "carbon:add"
const DelIcon = "carbon:delete"
const router = useRouter()
const route = useRoute()
const { globalCustomerCodes, onGlobalCustomerFilterChange } = useGlobalCustomerFilter()
const message = useMessage()
const loadingAvailableUsers = ref(false)
const loadingConfiguredSources = ref(false)
const loadingCustomers = ref(false)
const availableUsers = inject<Ref<string[]>>("assignable-users", ref([]))
const configuredSourcesList = ref<SourceName[]>([])
const customersList = ref<Customer[]>([])
// "Unassigned" selects alerts nobody holds (#1331): the work queue nobody has picked up.
const usersOptions = computed(() => [
	{ label: "Unassigned", value: ASSIGNEE_UNASSIGNED },
	...availableUsers.value.map(o => ({ label: o, value: o }))
])
const yesNoOptions = [
	{ label: "Yes", value: "true" },
	{ label: "No", value: "false" }
]
const OPENED_HELP =
	"When the alert reached the SOC (its SLA clock's opening), which later triggers never move. Local calendar days, both included."
const customersOptions = computed(() =>
	customersList.value.map(o => ({ label: `#${o.customer_code} - ${o.customer_name}`, value: o.customer_code }))
)
const sourcesOptions = computed(() => configuredSourcesList.value.map(o => ({ label: o, value: o })))
const statusOptions = [...STATUS_OPTIONS]
// UNTRIAGED is offered alongside the two stored verdicts because "not yet judged" is the
// slice an analyst working a review backlog actually wants.
const verdictOptions: { label: string; value: AlertVerdictFilter }[] = [
	{ label: "True positive", value: "TRUE_POSITIVE" },
	{ label: "False positive", value: "FALSE_POSITIVE" },
	{ label: "Not triaged", value: "UNTRIAGED" }
]
const falsePositiveReasonOptions: { label: string; value: FalsePositiveReason }[] = (
	[
		"EXPECTED_ACTIVITY",
		"KNOWN_APPLICATION",
		"AUTHORIZED_USER",
		"RULE_TOO_SENSITIVE",
		"OTHER"
	] as FalsePositiveReason[]
).map(value => ({ label: falsePositiveReasonLabel(value), value }))
// Most severe first. An alert whose source gave no severity counts as the deployment
// default (DEFAULT_ALERT_SEVERITY), so it is listed under that level (#1322).
const severityOptions: { label: string; value: AlertSeverity }[] = SEVERITIES.map(value => ({ label: value, value }))
const renderSeverityLabel = (option: SelectOption) => h(SeverityTag, { severity: option.value as AlertSeverity })
// P1 first (#1412): from the severity and the criticality of the agents the alert's assets are.
const priorityOptions: { label: string; value: AlertPriority }[] = PRIORITIES.map(value => ({ label: value, value }))
const renderPriorityLabel = (option: SelectOption) => h(PriorityTag, { priority: option.value as AlertPriority })
const typeOptions: { label: string; value: AlertsFilterTypes }[] = [
	{ label: "Status", value: "status" },
	{ label: "Severity", value: "severity" },
	{ label: "Priority", value: "priority" },
	{ label: "Opened", value: "opened" },
	{ label: "Asset Name", value: "assetName" },
	{ label: "Assigned To", value: "assignedTo" },
	{ label: "Tag", value: "tag" },
	{ label: "Title", value: "title" },
	{ label: "Customer Code", value: "customerCode" },
	{ label: "Source", value: "source" },
	{ label: "IoC", value: "iocValue" },
	{ label: "Verdict", value: "verdict" },
	{ label: "FP Reason", value: "verdictReason" },
	{ label: "Escalated", value: "escalated" },
	{ label: "Linked to Case", value: "linkedToCase" }
]

const filters = ref<AlertsListFilter[]>([])
const lastFilters = ref<AlertsListFilter[]>([])

const availableFilters = computed(() =>
	typeOptions
		.filter(o => !filters.value.map(f => f.type).includes(o.value))
		.map(t => ({ key: t.value, label: t.label }))
)

const isDirty = computed(() => !_isEqual(filters.value, lastFilters.value))

/** The Opened filter's two days, as the date picker reads them. */
function openedDays(value: AlertsListFilterValue): [string, string] | null {
	return Array.isArray(value) && value.length === 2 ? [value[0], value[1]] : null
}

function getFilterLabel(type: AlertsFilterTypes): string {
	return typeOptions.find(o => o.value === type)?.label || type
}

function addFilter(key: AlertsFilterTypes) {
	filters.value.push({ type: key, value: null })
}

function delFilter(key: AlertsFilterTypes) {
	filters.value = filters.value.filter(o => o.type !== key)
	submit()
}

function setFilter(newFilters: AlertsListFilter[]) {
	for (const newFilter of newFilters) {
		const filterIndex = filters.value.findIndex(o => o.type === newFilter.type)

		// The status counters pass a single status; the multi-select wants a list.
		const value = normalizeValue(newFilter.type, newFilter.value)

		if (filterIndex !== -1) {
			if (value && filters.value[filterIndex]) {
				filters.value[filterIndex].value = value
			} else {
				delFilter(newFilter.type)
			}
		} else if (value) {
			filters.value.push({ ...newFilter, value })
		}
	}

	loadOptionsForFilters()
	submit()
}

function reset() {
	filters.value = []
	submit()
}

function submit() {
	lastFilters.value = _cloneDeep(filters.value)
	emit("submit", lastFilters.value)
	setQueryString()
}

function setQueryString() {
	if (!useQueryString) return

	const query = filters.value
		.filter(filter => filter.value)
		.reduce<Record<string, string | string[]>>((acc, filter) => {
			acc[filter.type] = filter.value as string | string[]
			return acc
		}, {})

	router.replace({ query })
}

function getQueryString() {
	if (useQueryString) {
		filters.value = Object.entries(route.query)
			.filter(o => !!o[0] && !!o[1])
			.map(o => ({
				type: o[0] as AlertsFilterTypes,
				label: typeOptions.find(t => t.value === o[0])?.label || o[0],
				value: normalizeValue(o[0] as AlertsFilterTypes, o[1])
			}))
			.filter(o => o.value !== null)
	}
}

/**
 * The one shape each filter's value takes, wherever it comes from (query string, preset,
 * the status counters). customerCode, severity, priority and status are multi-valued: a repeated
 * param arrives as string[], a single one as a plain string, so they become lists. A value
 * the API would refuse (a hand-edited URL) is dropped, never sent: an unknown severity,
 * priority or status, an Opened range that is not two days in order, a yes/no that is neither.
 */
function normalizeValue(type: AlertsFilterTypes, raw: unknown): AlertsListFilterValue {
	if (raw === null || raw === undefined) {
		return null
	}
	switch (type) {
		case "customerCode":
			return _castArray(raw) as string[]
		case "severity": {
			const levels = _castArray(raw).filter((level): level is AlertSeverity =>
				SEVERITIES.includes(level as AlertSeverity)
			)
			return levels.length ? levels : null
		}
		case "priority": {
			const priorities = PRIORITIES.filter(priority => _castArray(raw).includes(priority))
			return priorities.length ? priorities : null
		}
		case "status": {
			const statuses = _castArray(raw).filter((status): status is AlertStatus =>
				STATUS_ORDER.includes(status as AlertStatus)
			)
			return statuses.length ? statuses : null
		}
		case "opened": {
			const days = _castArray(raw)
			return days.length === 2 && days.every(isDay) && days[0] <= days[1] ? (days as string[]) : null
		}
		case "escalated":
		case "linkedToCase":
			return raw === "true" || raw === "false" ? raw : null
		default:
			return raw as AlertsListFilterValue
	}
}

function getAvailableUsers() {
	loadingAvailableUsers.value = true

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
		.finally(() => {
			loadingAvailableUsers.value = false
		})
}

function getCustomers() {
	loadingCustomers.value = true

	Api.customers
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
		.finally(() => {
			loadingCustomers.value = false
		})
}

function getConfiguredSources() {
	loadingConfiguredSources.value = true

	Api.incidentManagement.sources
		.getConfiguredSources()
		.then(res => {
			if (res.data.success) {
				configuredSourcesList.value = res.data?.sources || []
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loadingConfiguredSources.value = false
		})
}

function applyGlobalCustomerCodeFilter() {
	if (filters.value.some(f => f.type === "customerCode" && f.value)) {
		return false
	}
	const codes = globalCustomerCodes.value
	if (!codes.length) {
		return false
	}
	filters.value.push({ type: "customerCode", value: [...codes] })
	return true
}

/**
 * Filter chips can appear without the "Add filter" dropdown ever opening — restored from the
 * query string, seeded from the global customer filter, or pushed by live sync. Fetch the option
 * lists those chips need, otherwise they render as bare codes with no way to change them.
 */
function loadOptionsForFilters() {
	const types = new Set(filters.value.map(f => f.type))

	if (types.has("assignedTo") && !availableUsers.value.length) {
		getAvailableUsers()
	}
	if (types.has("customerCode") && !customersList.value.length) {
		getCustomers()
	}
	if (types.has("source") && !configuredSourcesList.value.length) {
		getConfiguredSources()
	}
}

function load() {
	if (!availableUsers.value.length) {
		getAvailableUsers()
	}
	if (!customersList.value.length) {
		getCustomers()
	}
	if (!configuredSourcesList.value.length) {
		getConfiguredSources()
	}
}

onBeforeMount(() => {
	if (preset?.length) {
		filters.value = preset
			.map(o => ({ ...o, value: normalizeValue(o.type, o.value) }))
			.filter(o => o.value !== null)
	} else {
		getQueryString()
		applyGlobalCustomerCodeFilter()
	}

	if (filters.value.length) {
		loadOptionsForFilters()
		submit()
	}
})

// A preset locks the list to a fixed scope (embedded usages) — never live-sync those.
// setFilter() already upserts-or-deletes and submits, so a null value clears the filter.
if (!preset?.length) {
	onGlobalCustomerFilterChange(codes =>
		setFilter([{ type: "customerCode", value: codes.length ? [...codes] : null }])
	)
}

defineExpose({ setFilter })
</script>
