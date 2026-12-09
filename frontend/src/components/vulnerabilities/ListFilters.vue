<template>
	<div class="flex flex-wrap gap-3">
		<div v-for="filter of filters" :key="filter.type">
			<n-input-group v-if="filter.type === 'customer_codes'">
				<n-input-group-label size="small" class="flex! items-center gap-2">
					<Icon :name="CustomersIcon" />
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					size="small"
					:options="customersOptions"
					placeholder="Select..."
					:loading="loadingCustomers"
					multiple
					filterable
					clearable
					:max-tag-count="2"
					class="min-w-56!"
					:consistent-menu-width="false"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'severity'">
				<n-input-group-label size="small" class="flex! items-center gap-2">
					<Icon :name="SeverityIcon" />
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					:options="severityOptions"
					placeholder="Select..."
					size="small"
					class="w-30!"
					:consistent-menu-width="false"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'criticality'">
				<n-input-group-label size="small" class="flex! items-center gap-2">
					<Icon :name="CriticalityIcon" />
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					size="small"
					:options="CRITICALITY_FILTER_OPTIONS"
					:render-label="renderCriticality"
					placeholder="Select..."
					multiple
					clearable
					:max-tag-count="2"
					class="min-w-56!"
					:consistent-menu-width="false"
					data-testid="vulnerabilities-filter-criticality"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'tags'">
				<n-input-group-label size="small" class="flex! items-center gap-2">
					<Icon :name="TagsIcon" />
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					size="small"
					:options="limitTagFilter(tagOptions, filter.value as string[] | null)"
					:loading="loadingTags"
					placeholder="Select..."
					multiple
					filterable
					clearable
					:max-tag-count="2"
					class="min-w-56!"
					:consistent-menu-width="false"
					data-testid="vulnerabilities-filter-tags"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'epss_min'">
				<n-input-group-label size="small" class="flex! items-center gap-2">
					<Icon :name="EpssIcon" />
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					:options="EPSS_MIN_OPTIONS"
					placeholder="Select..."
					size="small"
					class="w-30!"
					:consistent-menu-width="false"
					data-testid="vulnerabilities-filter-epss"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group v-if="filter.type === 'agent_name'">
				<n-input-group-label size="small" class="flex! items-center gap-2">
					<Icon :name="AgentsIcon" />
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-select
					v-model:value="filter.value"
					:options="agentsOptions"
					placeholder="Select..."
					size="small"
					filterable
					class="w-50!"
					:loading="loadingAgents"
					:consistent-menu-width="false"
				/>
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group
				v-if="filter.type === 'cve_id' && (typeof filter.value === 'string' || filter.value === null)"
			>
				<n-input-group-label size="small" class="flex! items-center gap-2">
					<Icon :name="SearchIcon" />
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-input v-model:value="filter.value" autosize placeholder="Input..." size="small" class="min-w-60!" />
				<n-button size="small" secondary tabindex="-1" @click="delFilter(filter.type)">
					<template #icon>
						<Icon :name="DelIcon" />
					</template>
				</n-button>
			</n-input-group>

			<n-input-group
				v-if="filter.type === 'package_name' && (typeof filter.value === 'string' || filter.value === null)"
			>
				<n-input-group-label size="small" class="flex! items-center gap-2">
					<Icon :name="PackageIcon" />
					{{ getFilterLabel(filter.type) }}
				</n-input-group-label>
				<n-input v-model:value="filter.value" autosize placeholder="Input..." size="small" class="min-w-60!" />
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
			<n-button size="small" dashed @click="loadOptions()">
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
import type { VulnerabilitiesFilterTypes, VulnerabilitiesListFilter } from "./types.d"
import type { Agent, AssetContextOptions } from "@/types/agents"
import type { ApiError } from "@/types/common"
import type { Customer } from "@/types/customers"
import _cloneDeep from "lodash/cloneDeep"
import _isEqual from "lodash/isEqual"
import { NButton, NDropdown, NInput, NInputGroup, NInputGroupLabel, NSelect, useMessage } from "naive-ui"
import { computed, onBeforeMount, ref } from "vue"
import Api from "@/api"
import { allTagFilterOptions, limitTagFilter } from "@/components/agents/assetContext/assetContext"
import { CRITICALITY_FILTER_OPTIONS } from "@/components/agents/assetContext/criticality"
import { renderCriticality } from "@/components/agents/assetContext/renderCriticality"
import Icon from "@/components/common/Icon.vue"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter"
import { VulnerabilitySeverity } from "@/types/vulnerabilities"
import { getApiErrorMessage } from "@/utils"
import { EPSS_MIN_OPTIONS, FILTER_LABELS } from "./findings"

/** Without EPSS scores there is nothing to filter by. */
const { epssAvailable = true } = defineProps<{ epssAvailable?: boolean }>()

const emit = defineEmits<{
	(e: "submit", value: VulnerabilitiesListFilter[]): void
}>()

const SearchIcon = "carbon:search"
const AgentsIcon = "carbon:network-3"
const PackageIcon = "carbon:package"
const CustomersIcon = "carbon:user-multiple"
const SeverityIcon = "carbon:warning"
const CriticalityIcon = "carbon:bare-metal-server"
const EpssIcon = "carbon:chart-line"
const TagsIcon = "carbon:tag"

const AddIcon = "carbon:add"
const DelIcon = "carbon:delete"
const message = useMessage()
const loadingAgents = ref(false)
const loadingCustomers = ref(false)
const loadingTags = ref(false)
const agentsList = ref<Agent[]>([])
/** The tags in use on the agents the caller may see, added by a person or automatic (#1434). */
const assetOptions = ref<AssetContextOptions | null>(null)
const tagOptions = computed(() => allTagFilterOptions(assetOptions.value))
const customersList = ref<Customer[]>([])
const { globalCustomerCodes, onGlobalCustomerFilterChange } = useGlobalCustomerFilter()
const customersOptions = computed(() =>
	customersList.value.map(o => ({ label: `#${o.customer_code} - ${o.customer_name}`, value: o.customer_code }))
)

const agentsOptions = computed(() => agentsList.value.map(o => ({ label: o.hostname, value: o.hostname })))

const severityOptions = Object.values(VulnerabilitySeverity).map(severity => ({
	label: severity,
	value: severity
}))

const filters = ref<VulnerabilitiesListFilter[]>([])
const lastFilters = ref<VulnerabilitiesListFilter[]>([])

const availableFilters = computed(() =>
	Object.entries(FILTER_LABELS)
		.filter(([type]) => !filters.value.some(f => f.type === type) && (epssAvailable || type !== "epss_min"))
		.map(([key, label]) => ({ key, label }))
)

const isDirty = computed(() => !_isEqual(filters.value, lastFilters.value))

function getFilterLabel(type: VulnerabilitiesFilterTypes): string {
	return FILTER_LABELS[type]
}

function addFilter(key: VulnerabilitiesFilterTypes) {
	filters.value.push({ type: key, value: null })
}

function delFilter(key: VulnerabilitiesFilterTypes) {
	filters.value = filters.value.filter(o => o.type !== key)
	submit()
}

function setFilter(newFilters: VulnerabilitiesListFilter[]) {
	for (const newFilter of newFilters) {
		const filterIndex = filters.value.findIndex(o => o.type === newFilter.type)

		if (filterIndex !== -1) {
			if (newFilter.value && filters.value[filterIndex]) {
				filters.value[filterIndex].value = newFilter.value
			} else {
				delFilter(newFilter.type)
			}
		} else if (newFilter.value) {
			filters.value.push(newFilter)
		}
	}
	submit()
}

function reset() {
	filters.value = []
	submit()
}

function submit() {
	lastFilters.value = _cloneDeep(filters.value)
	emit("submit", lastFilters.value)
}

function getAgents() {
	loadingAgents.value = true

	Api.agents
		.getAgents({})
		.then(res => {
			if (res.data.success) {
				agentsList.value = res.data.agents || []
			} else {
				message.warning(res.data?.message || "Failed to load agents.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "Failed to load agents.")
		})
		.finally(() => {
			loadingAgents.value = false
		})
}

async function getTagOptions() {
	loadingTags.value = true
	try {
		const res = await Api.agents.getAssetContextOptions()
		if (res.data.success) {
			assetOptions.value = res.data
		} else {
			message.warning(res.data?.message || "Failed to load the tags.")
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Failed to load the tags.")
	} finally {
		loadingTags.value = false
	}
}

function getCustomers() {
	loadingCustomers.value = true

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
		.finally(() => {
			loadingCustomers.value = false
		})
}

function applyGlobalCustomerCodeFilter() {
	if (filters.value.some(f => f.type === "customer_codes" && f.value)) {
		return false
	}
	const codes = globalCustomerCodes.value
	if (!codes.length) {
		return false
	}
	filters.value.push({ type: "customer_codes", value: [...codes] })
	return true
}

/** What the pickers offer. */
function loadOptions() {
	getAgents()
	getCustomers()
	getTagOptions()
}

// Submitted before the list's first request, which would otherwise ask for every customer's.
onBeforeMount(() => {
	if (applyGlobalCustomerCodeFilter()) {
		submit()
		loadOptions()
	}
})

// setFilter() already upserts-or-deletes and submits, so a null value clears the filter.
onGlobalCustomerFilterChange(codes => {
	if (!customersList.value.length) {
		getCustomers()
	}
	setFilter([{ type: "customer_codes", value: codes.length ? [...codes] : null }])
})

defineExpose({ setFilter })
</script>
