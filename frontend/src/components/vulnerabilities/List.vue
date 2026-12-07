<template>
	<div class="flex flex-col gap-4">
		<n-alert type="info">
			Vulnerability Overview provides real-time vulnerability data from Wazuh Indexer with EPSS scoring and
			detailed package information.
		</n-alert>

		<VulnerabilityStats :filters class="my-8" @update:severity="selectSeverity" @update:package="selectPackage" />

		<div ref="header" class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
			<div class="flex flex-wrap items-center gap-2">
				<n-radio-group v-model:value="view" size="small" data-testid="vulnerabilities-view">
					<n-radio-button value="cve">By CVE</n-radio-button>
					<n-radio-button value="findings">Findings</n-radio-button>
				</n-radio-group>
				<n-input-group class="w-auto!">
					<n-input-group-label size="small">Sort by</n-input-group-label>
					<n-select
						v-model:value="sortBy"
						size="small"
						:options="SORT_OPTIONS"
						:show-checkmark="false"
						class="w-40!"
						data-testid="vulnerabilities-sort"
					/>
				</n-input-group>
			</div>

			<div class="flex grow items-center justify-end gap-2">
				<n-pagination
					v-model:page="currentPage"
					v-model:page-size="pageSize"
					:page-slot
					:page-sizes
					:item-count="totalCount"
					:show-size-picker
				/>
				<n-badge :show="filtered" dot type="success" :offset="[-4, 0]">
					<n-button
						size="small"
						secondary
						aria-label="Filters"
						data-testid="vulnerabilities-filters"
						@click="showFiltersView = !showFiltersView"
					>
						<template #icon>
							<Icon :name="FilterIcon" />
						</template>
					</n-button>
				</n-badge>
			</div>
		</div>

		<CollapseKeepAlive :show="showFiltersView" embedded arrow="top-right">
			<ListFilters ref="filtersRef" class="p-3" :epss-available="!noScores" @submit="applyFilters" />
		</CollapseKeepAlive>

		<n-alert v-if="noScores" type="warning" data-testid="vulnerabilities-no-epss">{{ noScores }}</n-alert>

		<n-alert v-if="unassessed" type="info" data-testid="vulnerabilities-unassessed">
			{{ unassessed }}
			<n-button text type="primary" @click="includeUnassessed">Include them</n-button>
		</n-alert>

		<!-- Vulnerability List -->
		<n-spin :show="loading">
			<div class="my-3">
				<n-alert v-if="problem" type="error" data-testid="vulnerabilities-problem">{{ problem }}</n-alert>
				<div
					v-else-if="list.length"
					class="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
				>
					<template v-for="(item, index) of list" :key="JSON.stringify(item) + index">
						<VulnerabilityCveCard v-if="item.hosts != null" :vulnerability="item" :filters="query" />
						<VulnerabilityCard v-else :vulnerability="item" />
					</template>
				</div>
				<template v-else>
					<n-empty
						v-if="!loading"
						:description="answer?.message || 'No vulnerabilities found'"
						class="h-48 justify-center"
					/>
				</template>
			</div>
		</n-spin>

		<div v-if="list.length >= 9" class="flex justify-end">
			<n-pagination
				v-model:page="currentPage"
				v-model:page-size="pageSize"
				:page-slot
				:page-sizes
				:item-count="totalCount"
				:show-size-picker
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { VulnerabilitiesListFilter } from "./types"
import type { ApiError } from "@/types/common"
import type { FlaskBaseResponse } from "@/types/flask"
import type { VulnerabilitySearchResponse, VulnerabilitySeverity, VulnerabilitySort } from "@/types/vulnerabilities"
import { useResizeObserver, useStorage, watchDebounced } from "@vueuse/core"
import axios from "axios"
import {
	NAlert,
	NBadge,
	NButton,
	NEmpty,
	NInputGroup,
	NInputGroupLabel,
	NPagination,
	NRadioButton,
	NRadioGroup,
	NSelect,
	NSpin
} from "naive-ui"
import { computed, onBeforeUnmount, ref, watch } from "vue"
import Api from "@/api"
import { NOT_SET } from "@/components/agents/assetContext/criticality"
import CollapseKeepAlive from "@/components/common/CollapseKeepAlive.vue"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"
import { epssProblem, SORT_OPTIONS, toQuery } from "./findings"
import ListFilters from "./ListFilters.vue"
import VulnerabilityCard from "./VulnerabilityCard.vue"
import VulnerabilityCveCard from "./VulnerabilityCveCard.vue"
import VulnerabilityStats from "./VulnerabilityStats/VulnerabilityStats.vue"

const FAILED = "An error occurred. Please try again later."

const loading = ref(false)
const answer = ref<(FlaskBaseResponse & VulnerabilitySearchResponse) | null>(null)
/** Why the list couldn't be read. An empty list would read as good news. */
const problem = ref<string | null>(null)
const list = computed(() => answer.value?.vulnerabilities || [])
const totalCount = computed(() => answer.value?.total_count || 0)

/** By CVE first (#1424): in EPSS order the top CVE's agents would fill the first pages of findings. */
const view = ref<"cve" | "findings">("cve")
const sortBy = ref<VulnerabilitySort>("epss")
const currentPage = ref(1)
const pageSizes = [10, 25, 50, 100]
const pageSize = ref(pageSizes[1])
const pageSlot = ref(8)
const showSizePicker = ref(true)
const header = ref()
const showFiltersView = useStorage<boolean>("agents-vulnerability-list-filters-view-state", false, localStorage)

const filtersRef = ref<{ setFilter: (payload: VulnerabilitiesListFilter[]) => void } | null>(null)
const filters = ref<VulnerabilitiesListFilter[]>([])
const query = computed(() => toQuery(filters.value))

const filtered = computed<boolean>(() => {
	return !!filters.value.length
})

const noScores = computed(() => answer.value && epssProblem(answer.value))

/** A fleet nobody has assessed must not read as a clean one. */
const unassessed = computed(() => {
	const agents = answer.value?.agents_without_criticality
	if (!agents) return null
	return agents === 1
		? "1 agent has no criticality set, so the filter leaves it out."
		: `${agents.toLocaleString()} agents have no criticality set, so the filter leaves them out.`
})

const FilterIcon = "carbon:filter-edit"

let abortController: AbortController | null = null

function getList() {
	abortController?.abort()
	abortController = new AbortController()

	loading.value = true

	Api.vulnerabilities
		.searchVulnerabilities(
			{
				...query.value,
				sort_by: sortBy.value,
				group_by: view.value === "cve" ? "cve" : undefined,
				page: currentPage.value,
				page_size: pageSize.value
			},
			abortController.signal
		)
		.then(res => {
			loading.value = false
			answer.value = res.data
			problem.value = res.data.success ? null : res.data.message || FAILED
		})
		.catch(err => {
			if (!axios.isCancel(err)) {
				loading.value = false
				answer.value = null
				problem.value = getApiErrorMessage(err as ApiError) || FAILED
			}
		})
}

function selectSeverity(value: VulnerabilitySeverity) {
	showFiltersView.value = true
	filtersRef.value?.setFilter([{ type: "severity", value }])
}

function selectPackage(value: string) {
	showFiltersView.value = true
	filtersRef.value?.setFilter([{ type: "package_name", value }])
}

function includeUnassessed() {
	showFiltersView.value = true
	filtersRef.value?.setFilter([{ type: "criticality", value: [...(query.value.criticality ?? []), NOT_SET] }])
}

function applyFilters(newFilters: VulnerabilitiesListFilter[]) {
	filters.value = newFilters
}

// Another list starts from its first page, in the same request.
watch(
	[filters, view, sortBy, pageSize],
	() => {
		currentPage.value = 1
	},
	{ deep: true }
)

watchDebounced([filters, view, sortBy, pageSize, currentPage], getList, { deep: true, debounce: 300, immediate: true })

useResizeObserver(header, entries => {
	const entry = entries[0]
	if (!entry) return

	const { width } = entry.contentRect

	pageSlot.value = width < 700 ? 5 : 8
	showSizePicker.value = width > 550
})

// Cancel anything still in flight when this component goes away: without it the
// request outlives the view — the backend keeps working for a page nobody is
// looking at, and the response resolves into a destroyed scope (#1072).
onBeforeUnmount(() => {
	abortController?.abort()
})
</script>
