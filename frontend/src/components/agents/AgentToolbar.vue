<template>
	<n-card class="agent-toolbar @container w-full max-w-full min-w-85 overflow-hidden" content-class="p-0!">
		<div class="flex h-full flex-col gap-6 overflow-hidden px-4 py-3">
			<div class="flex flex-col gap-3">
				<!-- Below 24rem (the page's side column) the buttons go under the count rather than squeeze it. -->
				<div class="flex flex-col gap-2 @sm:flex-row @sm:items-center @sm:justify-between">
					<div class="text-secondary whitespace-nowrap">
						<strong v-if="agentsFilteredLength !== agentsLength">{{ agentsFilteredLength }}</strong>
						<span v-if="agentsFilteredLength !== agentsLength">/</span>
						<strong class="font-mono">{{ agentsLength }}</strong>
						Agents
					</div>

					<div class="flex flex-wrap items-center gap-2">
						<n-button secondary size="small" data-testid="agents-import" @click="emit('import')">
							<template #icon>
								<Icon :name="ImportIcon" />
							</template>
							Import
						</n-button>
						<n-button
							secondary
							size="small"
							:disabled="!canExport"
							:loading="exporting"
							title="Every agent the search and filters match, as a CSV file"
							data-testid="agents-export"
							@click="emit('export')"
						>
							<template #icon>
								<Icon :name="ExportIcon" />
							</template>
							Export
						</n-button>
						<n-dropdown
							v-if="enableSyncVulnerabilitiesDropdown"
							placement="bottom-start"
							trigger="click"
							:options="syncDropdownOptions"
							@select="emit('run', $event)"
						>
							<n-button :loading="syncing" secondary size="small" @click="load()">Sync</n-button>
						</n-dropdown>
						<n-button v-else :loading="syncing" secondary size="small" @click="emit('run', 'sync-agents')">
							Sync
						</n-button>
					</div>
				</div>
				<n-input v-model:value="textFilter" placeholder="Search for an agent" clearable>
					<template #prefix>
						<Icon :name="SearchIcon" />
					</template>
				</n-input>
				<n-form-item label="Customer" :show-feedback="false" class="mt-2 mb-0!">
					<n-select
						v-model:value="customerCodes"
						:options="customersOptions"
						:loading="loadingCustomersList"
						placeholder="All customers"
						multiple
						filterable
						clearable
						size="small"
					/>
				</n-form-item>
				<div class="grid grid-cols-2 gap-x-3 gap-y-2">
					<n-form-item label="Criticality" :show-feedback="false" class="mb-0!">
						<n-select
							v-model:value="criticality"
							:options="CRITICALITY_FILTER_OPTIONS"
							:render-label="renderCriticality"
							placeholder="Any"
							multiple
							clearable
							max-tag-count="responsive"
							size="small"
							data-testid="agents-filter-criticality"
						/>
					</n-form-item>
					<n-form-item label="Sort by" :show-feedback="false" class="mb-0!">
						<n-select
							v-model:value="sortBy"
							:options="SORT_OPTIONS"
							size="small"
							data-testid="agents-sort"
						/>
					</n-form-item>
					<n-form-item label="Role" :show-feedback="false" class="mb-0!">
						<n-select
							v-model:value="role"
							:options="roleOptions"
							placeholder="Any"
							filterable
							clearable
							size="small"
							data-testid="agents-filter-role"
						/>
					</n-form-item>
					<n-form-item label="Tags" :show-feedback="false" class="mb-0!">
						<n-select
							v-model:value="tags"
							:options="tagOptions"
							placeholder="Any"
							multiple
							filterable
							clearable
							max-tag-count="responsive"
							:consistent-menu-width="false"
							size="small"
							data-testid="agents-filter-tags"
						/>
					</n-form-item>
				</div>
				<div v-if="incompleteCount" class="text-secondary text-xs" data-testid="agents-incomplete">
					{{ agentsText(incompleteCount) }} not fully checked for automatic tags
					<span class="inline-flex gap-3">
						<n-popover trigger="click" to="body" :style="{ maxWidth: '400px' }">
							<template #trigger>
								<n-button text size="tiny" type="primary">Why?</n-button>
							</template>
							<ul
								class="m-0 flex list-none flex-col gap-2 p-0 text-sm"
								data-testid="agents-incomplete-why"
							>
								<li v-for="(count, state) of incomplete" :key="state">
									<strong>
										{{ count?.toLocaleString() }} · {{ INVENTORY_PROBLEMS[state].label }}
									</strong>
									<div>{{ INVENTORY_PROBLEMS[state].hint }}</div>
								</li>
							</ul>
						</n-popover>
						<n-button
							text
							size="tiny"
							type="primary"
							data-testid="agents-incomplete-show"
							@click="incompleteOnly = !incompleteOnly"
						>
							{{ incompleteOnly ? "Show all agents" : "Show them" }}
						</n-button>
					</span>
				</div>
			</div>

			<!-- Selection Mode, Bulk Edit & Bulk Delete Section -->
			<n-card embedded content-class="flex flex-col gap-3" size="small" class="hidden! lg:flex!">
				<div v-if="!hideSelectionSwitch" class="flex items-center gap-2">
					<n-switch v-model:value="selectionMode" @update:value="emit('update:selection-mode', $event)">
						<template #checked>Selection ON</template>
						<template #unchecked>Selection OFF</template>
					</n-switch>
				</div>

				<p v-if="selectionMode" class="text-secondary-color text-xs">
					Tick agents, or select all that match the search and filters, to edit or delete them together. Bulk
					Delete also works by filter.
				</p>

				<div class="flex items-center justify-between gap-2">
					<n-button
						secondary
						size="small"
						:disabled="!canSelectAll"
						data-testid="agents-select-all"
						@click="emit('select-all')"
					>
						Select all {{ agentsFilteredLength?.toLocaleString() }}
					</n-button>
					<n-button v-if="selectedCount" size="small" quaternary @click="emit('clear-selection')">
						Clear
					</n-button>
				</div>

				<div class="flex items-center gap-2">
					<n-button
						type="primary"
						secondary
						size="small"
						:disabled="!selectedCount || tooManyToEdit"
						data-testid="agents-bulk-edit"
						@click="emit('bulk-edit')"
					>
						<template #icon>
							<Icon :name="EditIcon" />
						</template>
						Edit {{ selectedCount ? selectedCount.toLocaleString() : "" }}
					</n-button>
					<n-button type="error" secondary size="small" :disabled="syncing" @click="emit('bulk-delete')">
						<template #icon>
							<Icon :name="DeleteIcon" />
						</template>
						{{ selectedCount ? `Delete ${selectedCount.toLocaleString()}` : "Bulk Delete" }}
					</n-button>
				</div>

				<p v-if="tooManyToEdit" class="text-secondary-color text-xs" data-testid="agents-too-many">
					Up to {{ MAX_AGENTS.toLocaleString() }} agents can be edited at a time.
				</p>
			</n-card>

			<div class="hidden grow flex-col overflow-hidden lg:flex">
				<n-scrollbar>
					<div v-if="agentsCritical?.length" class="mb-5">
						<div class="mb-2">
							Critical Assets
							<small class="text-secondary font-mono">({{ agentsCritical.length }})</small>
						</div>
						<div class="flex flex-col gap-2">
							<n-tag
								v-for="agent in agentsCritical"
								:key="agent.agent_id"
								type="error"
								:bordered="false"
								class="cursor-pointer!"
								@click="emit('click', agent)"
							>
								{{ agent.hostname }}
							</n-tag>
						</div>
					</div>
					<div v-if="agentsOnline?.length">
						<div class="mb-2">
							Online Agents
							<small class="text-secondary font-mono">({{ agentsOnline.length }})</small>
						</div>
						<div class="flex flex-col gap-2">
							<n-tag
								v-for="agent in agentsOnline"
								:key="agent.agent_id"
								type="success"
								:bordered="false"
								class="cursor-pointer!"
								@click="emit('click', agent)"
							>
								{{ agent.hostname }}
							</n-tag>
						</div>
					</div>
				</n-scrollbar>
			</div>
		</div>
	</n-card>
</template>

<script setup lang="ts">
import type { DropdownMixedOption } from "naive-ui/es/dropdown/src/interface"
import type { AgentsSort, CriticalityFilterValue } from "./assetContext/criticality"
import type { Agent, AssetContextOptions, AssetContextSummary } from "@/types/agents"
import type { ApiError } from "@/types/common"
import type { Customer } from "@/types/customers"
import { useWindowSize } from "@vueuse/core"
import _isEqual from "lodash/isEqual"
import _sum from "lodash/sum"
import {
	NButton,
	NCard,
	NDropdown,
	NFormItem,
	NInput,
	NPopover,
	NScrollbar,
	NSelect,
	NSwitch,
	NTag,
	useMessage
} from "naive-ui"
import { computed, h, onBeforeMount, ref, toRefs } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter"
import { getApiErrorMessage } from "@/utils"
import { allTagFilterOptions, INVENTORY_PROBLEMS } from "./assetContext/assetContext"
import { CRITICALITY_FILTER_OPTIONS } from "./assetContext/criticality"
import { renderCriticality } from "./assetContext/renderCriticality"
import { agentsText, MAX_AGENTS } from "./bulkEdit/bulkEdit"

const props = defineProps<{
	modelValue: string
	syncing?: boolean
	enableSyncVulnerabilitiesDropdown?: boolean
	agentsLength?: number
	agentsFilteredLength?: number
	agentsCritical?: Agent[]
	agentsOnline?: Agent[]
	selectedCount?: number
	/** Whether the search and filters match an agent that isn't selected yet. */
	canSelectAll?: boolean
	/** Whether the list holds an agent to export (#1440), and is read. */
	canExport?: boolean
	exporting?: boolean
	hideSelectionSwitch?: boolean
	/** Roles and tags in use, for the asset context filters (#1410). */
	assetOptions?: AssetContextOptions | null
	/** How many agents couldn't be fully checked for automatic tags (#1434), by the reason. */
	incomplete?: Partial<Record<NonNullable<AssetContextSummary["inventory"]>, number>>
}>()

const emit = defineEmits<{
	(e: "run", value: "sync-agents" | `sync-vulnerabilities:${string}`): void
	(e: "update:modelValue", value: string): void
	(e: "click", value: Agent): void
	(e: "bulk-edit"): void
	(e: "bulk-delete"): void
	/** Import an asset list (#1430). */
	(e: "import"): void
	/** Export what the search and filters match (#1440). */
	(e: "export"): void
	(e: "update:selection-mode", value: boolean): void
	(e: "select-all"): void
	(e: "clear-selection"): void
}>()

const {
	modelValue,
	syncing,
	agentsLength,
	agentsFilteredLength,
	agentsCritical,
	agentsOnline,
	enableSyncVulnerabilitiesDropdown,
	selectedCount,
	canSelectAll,
	canExport,
	exporting,
	hideSelectionSwitch,
	assetOptions,
	incomplete
} = toRefs(props)

const SearchIcon = "carbon:search"
const EditIcon = "carbon:edit"
const ImportIcon = "carbon:document-import"
const ExportIcon = "carbon:document-export"
const DeleteIcon = "carbon:trash-can"
const message = useMessage()
const { applyGlobalCustomerPrefill, onGlobalCustomerFilterChange } = useGlobalCustomerFilter()

const customerCodes = defineModel<string[]>("customerCodes", { default: () => [] })
const criticality = defineModel<CriticalityFilterValue[]>("criticality", { default: () => [] })
const role = defineModel<string | null>("role", { default: null })
const tags = defineModel<string[]>("tags", { default: () => [] })
const sortBy = defineModel<AgentsSort>("sortBy", { default: "agent_id" })
/** List only the agents that weren't fully checked. */
const incompleteOnly = defineModel<boolean>("incompleteOnly", { default: false })

const SORT_OPTIONS: { label: string; value: AgentsSort }[] = [
	{ label: "Agent ID", value: "agent_id" },
	{ label: "Criticality", value: "criticality" }
]

const tooManyToEdit = computed(() => (selectedCount.value ?? 0) > MAX_AGENTS)

const roleOptions = computed(() => (assetOptions.value?.roles ?? []).map(value => ({ label: value, value })))
const tagOptions = computed(() => allTagFilterOptions(assetOptions.value))
const incompleteCount = computed(() => _sum(Object.values(incomplete.value ?? {})))

const textFilter = computed<string>({
	get() {
		return modelValue.value
	},
	set(value) {
		emit("update:modelValue", value)
	}
})

const selectionMode = defineModel<boolean>("selectionMode", { default: true, required: false })

const loadingCustomersList = ref(false)
const customersList = ref<Customer[]>([])
const { width: winWidth } = useWindowSize()

const customersOptions = computed(() =>
	customersList.value.map(o => ({ label: `#${o.customer_code} - ${o.customer_name}`, value: o.customer_code }))
)

const syncDropdownOptions = computed(() => {
	const options: DropdownMixedOption[] = [
		{
			label: "Sync Agents",
			key: "sync-agents"
		}
	]

	if (winWidth.value > 550) {
		options.push({
			label: `Sync Agent Vulnerabilities${loadingCustomersList.value ? "..." : ""}`,
			key: "sync-vulnerabilities",
			disabled: loadingCustomersList.value,
			children: loadingCustomersList.value
				? undefined
				: [
						{
							label: () => h("div", { class: "pl-2" }, "Select a Customer"),
							type: "group",
							children: customersList.value.map(o => ({
								label: `#${o.customer_code} - ${o.customer_name}`,
								key: `sync-vulnerabilities:${o.customer_code}`
							}))
						}
					]
		})
	} else {
		options.push({
			label: () => h("div", { class: "pl-2" }, "Select a Customer"),
			type: "group",
			children: customersList.value.map(o => ({
				label: `#${o.customer_code} - ${o.customer_name}`,
				key: `sync-vulnerabilities:${o.customer_code}`
			}))
		})
	}

	return options
})

function getCustomers() {
	loadingCustomersList.value = true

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
			loadingCustomersList.value = false
		})
}

function load() {
	if (!customersList.value.length) {
		getCustomers()
	}
}

onBeforeMount(() => {
	getCustomers()
	const draft = { customerCodes: customerCodes.value }
	applyGlobalCustomerPrefill("customerCodes", draft, { multiple: true })
	customerCodes.value = (draft.customerCodes as string[]) || []
})

// This toolbar drives a multi-customer list, so the whole selection carries over rather than
// codes[0]. The watcher on the parent's customerCodesFilter turns the assignment into a re-fetch.
onGlobalCustomerFilterChange(codes => {
	if (!_isEqual(codes, customerCodes.value)) {
		customerCodes.value = [...codes]
	}
})
</script>
