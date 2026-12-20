<template>
	<n-card class="agent-toolbar w-full max-w-full overflow-hidden" content-class="p-0! flex grow flex-col min-h-0">
		<n-scrollbar class="toolbar-scroll" content-class="toolbar-scroll-content">
			<div class="toolbar-actions" role="toolbar" aria-label="Agents actions">
				<n-popover
					v-model:show="showSelectMenu"
					trigger="click"
					placement="bottom-start"
					to="body"
					:show-arrow="false"
					:style="{ padding: 0 }"
				>
					<template #trigger>
						<n-button
							size="small"
							:type="selectedCount ? 'primary' : 'default'"
							:secondary="!!selectedCount"
							class="toolbar-action"
							title="Tick agents in the list to edit or delete them together"
							data-testid="agents-select"
						>
							<template #icon>
								<Icon :name="selectedCount ? CheckedIcon : UncheckedIcon" />
							</template>
							<template v-if="selectedCount">{{ selectedCount.toLocaleString() }} selected</template>
							<template v-else>Select</template>
						</n-button>
					</template>
					<div class="select-menu" role="menu" aria-label="Selection" data-testid="agents-select-menu">
						<div class="select-menu-head">
							<span>Selection</span>
							<span class="font-mono">
								{{ (selectedCount ?? 0).toLocaleString() }} of {{ agentsFilteredLength?.toLocaleString() }}
							</span>
						</div>
						<button
							type="button"
							class="select-menu-item"
							:disabled="!canSelectAll"
							data-testid="agents-select-all"
							@click="pick('select-all')"
						>
							<Icon :name="SelectAllIcon" :size="14" />
							<span>Select all {{ agentsFilteredLength?.toLocaleString() }}</span>
							<span class="select-menu-hint">listed</span>
						</button>
						<button
							type="button"
							class="select-menu-item"
							:disabled="!selectedCount"
							data-testid="agents-clear-selection"
							@click="pick('clear-selection')"
						>
							<Icon :name="ClearIcon" :size="14" />
							<span>Clear selection</span>
						</button>

						<div class="select-menu-head bordered">
							<span>Selected agents</span>
						</div>
						<template v-if="selectedCount">
							<button
								type="button"
								class="select-menu-item"
								:disabled="tooManyToEdit"
								data-testid="agents-bulk-edit"
								@click="pick('bulk-edit')"
							>
								<Icon :name="EditIcon" :size="14" />
								<span>Edit {{ agentsText(selectedCount) }}…</span>
							</button>
							<p v-if="tooManyToEdit" class="select-menu-note" data-testid="agents-too-many">
								Up to {{ MAX_AGENTS.toLocaleString() }} agents can be edited at a time.
							</p>
							<button
								type="button"
								class="select-menu-item danger"
								:disabled="syncing"
								data-testid="agents-bulk-delete"
								@click="pick('bulk-delete')"
							>
								<Icon :name="DeleteIcon" :size="14" />
								<span>Delete {{ agentsText(selectedCount) }}…</span>
							</button>
						</template>
						<p v-else class="select-menu-note">Tick agents in the list to edit or delete them together.</p>

						<div class="select-menu-head bordered">
							<span>Without selecting</span>
						</div>
						<button
							type="button"
							class="select-menu-item danger"
							:disabled="syncing"
							data-testid="agents-delete-by-filter"
							@click="pick('bulk-delete')"
						>
							<Icon :name="DeleteIcon" :size="14" />
							<span>Delete by filter…</span>
						</button>
					</div>
				</n-popover>

				<n-dropdown
					v-if="enableSyncVulnerabilitiesDropdown"
					placement="bottom-start"
					trigger="click"
					:options="syncDropdownOptions"
					@select="emit('run', $event)"
				>
					<n-button
						:loading="syncing"
						size="small"
						class="toolbar-action"
						title="Sync the agents, or one customer's vulnerabilities"
						@click="load()"
					>
						<template #icon>
							<Icon :name="SyncIcon" />
						</template>
						Sync
						<Icon :name="MenuIcon" :size="12" class="toolbar-caret" />
					</n-button>
				</n-dropdown>
				<n-button
					v-else
					:loading="syncing"
					size="small"
					class="toolbar-action"
					title="Sync the agents now"
					@click="emit('run', 'sync-agents')"
				>
					<template #icon>
						<Icon :name="SyncIcon" />
					</template>
					Sync
				</n-button>

				<n-popover
					v-model:show="showFileMenu"
					trigger="click"
					placement="bottom-end"
					to="body"
					:show-arrow="false"
					:style="{ padding: 0 }"
				>
					<template #trigger>
						<n-button
							size="small"
							class="toolbar-action"
							:loading="exporting"
							title="Import an asset list, or export this list as CSV"
							data-testid="agents-import-export"
						>
							<template #icon>
								<Icon :name="ImportExportIcon" />
							</template>
							Import / Export
							<Icon :name="MenuIcon" :size="12" class="toolbar-caret" />
						</n-button>
					</template>
					<div class="select-menu" role="menu" aria-label="Import or export">
						<button type="button" class="select-menu-item" data-testid="agents-import" @click="pickFile('import')">
							<Icon :name="ImportIcon" :size="14" />
							<span>Import an asset list (CSV)…</span>
						</button>
						<button
							type="button"
							class="select-menu-item"
							:disabled="!canExport || exporting"
							title="Every agent the search and filters match, as a CSV file"
							data-testid="agents-export"
							@click="pickFile('export')"
						>
							<Icon :name="ExportIcon" :size="14" />
							<span>Export this list as CSV</span>
						</button>
					</div>
				</n-popover>
			</div>

			<div class="toolbar-search" :class="{ filled: !!textFilter }">
				<Icon :name="SearchIcon" :size="14" class="toolbar-search-icon" />
				<input v-model="textFilter" type="text" aria-label="Search for an agent" placeholder="Search hostname, IP, ID" />
				<button
					v-if="textFilter"
					type="button"
					class="toolbar-search-clear"
					aria-label="Clear the search"
					title="Clear the search"
					data-testid="agents-search-clear"
					@click="textFilter = ''"
				>
					<Icon :name="ClearIcon" :size="12" />
				</button>
			</div>

			<div class="toolbar-count" data-testid="agents-count">
				<span>
					<template v-if="agentsFilteredLength !== agentsLength">
						<strong class="font-mono">{{ agentsFilteredLength?.toLocaleString() }}</strong>
						of
						<span class="font-mono">{{ agentsLength?.toLocaleString() }}</span>
					</template>
					<strong v-else class="font-mono">{{ agentsLength?.toLocaleString() }}</strong>
					agents
				</span>
				<n-button
					v-if="filtersOn"
					text
					size="tiny"
					class="toolbar-reset"
					:title="`Turn off ${filtersOn === 1 ? 'the filter' : `the ${filtersOn} filters`} and clear the search`"
					data-testid="agents-reset-filters"
					@click="resetFilters()"
				>
					<template #icon>
						<Icon :name="ClearIcon" :size="12" />
					</template>
					Reset filters
				</n-button>
			</div>

			<div class="toolbar-filters">
				<FilterRow
					label="Customer"
					:active="customerCodes.length > 0"
					panel-width="300px"
					data-testid="agents-filter-customer"
					@clear="customerCodes = []"
				>
					<template v-if="customerCodes.length">
						<span class="truncate font-mono">{{ customerSummary.text }}</span>
						<span v-if="customerSummary.more" class="toolbar-badge">+{{ customerSummary.more }}</span>
					</template>
					<span v-else>All</span>
					<template #panel>
						<div class="toolbar-panel">
							<n-input
								v-if="customersList.length > 6"
								v-model:value="customerSearch"
								size="small"
								placeholder="Find a customer"
								clearable
								class="toolbar-panel-search"
							/>
							<n-scrollbar style="max-height: 280px">
								<n-spin :show="loadingCustomersList" :size="16">
									<div
										v-for="customer of customersShown"
										:key="customer.customer_code"
										class="toolbar-option"
										data-testid="agents-customer-option"
									>
										<n-checkbox
											:checked="customerCodes.includes(customer.customer_code)"
											@update:checked="toggleCustomer(customer.customer_code)"
										>
											<span class="font-mono">{{ customer.customer_code }}</span>
											<span class="text-secondary ml-2 text-xs">{{ customer.customer_name }}</span>
										</n-checkbox>
										<n-button
											text
											size="tiny"
											type="primary"
											class="toolbar-option-only"
											:aria-label="`Only ${customer.customer_code}`"
											@click="customerCodes = [customer.customer_code]"
										>
											only
										</n-button>
									</div>
									<p v-if="!customersShown.length" class="toolbar-panel-empty">No customer matches</p>
								</n-spin>
							</n-scrollbar>
							<div class="toolbar-panel-footer">
								<span class="font-mono">{{ customerCodes.length }} of {{ customersList.length }}</span>
								<n-button text size="tiny" type="primary" @click="customerCodes = []">All customers</n-button>
							</div>
						</div>
					</template>
				</FilterRow>

				<CriticalityRow v-model="criticality" data-testid="agents-filter-criticality" />

				<FilterRow
					label="Role · Tags"
					:active="!!role || tags.length > 0"
					panel-width="320px"
					data-testid="agents-filter-role-tags"
					@clear="clearRoleAndTags()"
				>
					<span class="truncate">{{ roleTagsSummary(role, tags) }}</span>
					<template #panel="{ close }">
						<div class="toolbar-panel">
							<div class="toolbar-panel-title">
								<span>Role</span>
								<span>one</span>
							</div>
							<n-scrollbar style="max-height: 160px">
								<div role="radiogroup" aria-label="Role" data-testid="agents-filter-role">
									<button
										v-for="option of roleChoices"
										:key="option.label"
										type="button"
										role="radio"
										class="toolbar-choice"
										:aria-checked="role === option.value"
										@click="role = option.value"
									>
										<span class="toolbar-radio" :class="{ on: role === option.value }" />
										<span :class="{ 'text-secondary': option.value === null }">{{ option.label }}</span>
									</button>
								</div>
							</n-scrollbar>
							<div class="toolbar-panel-title border-t">
								<span>Tags · all of</span>
								<span>max {{ TAG_FILTERS_MAX }}</span>
							</div>
							<n-input
								v-if="tagOptions.length > 6"
								v-model:value="tagSearch"
								size="small"
								placeholder="Find a tag"
								clearable
								class="toolbar-panel-search"
							/>
							<n-scrollbar style="max-height: 220px">
								<div data-testid="agents-filter-tags">
									<div v-for="option of tagsShown" :key="option.value" class="toolbar-option">
										<n-checkbox
											:checked="tags.includes(option.value)"
											:disabled="option.disabled"
											@update:checked="toggleTag(option.value)"
										>
											<span class="font-mono">{{ option.label }}</span>
										</n-checkbox>
										<span v-if="automaticTags.has(option.value)" class="text-secondary font-mono text-[10px]">
											auto
										</span>
									</div>
									<p v-if="!tagsShown.length" class="toolbar-panel-empty">
										{{ tagOptions.length ? "No tag matches" : "No tags yet" }}
									</p>
								</div>
							</n-scrollbar>
							<div class="toolbar-panel-footer">
								<n-button text size="tiny" type="primary" @click="clearRoleAndTags()">Clear both</n-button>
								<n-button size="tiny" type="primary" @click="close()">Done</n-button>
							</div>
						</div>
					</template>
				</FilterRow>

				<FilterRow label="Sort" panel-width="200px" data-testid="agents-sort">
					<span>{{ SORT_LABELS[sortBy] }}</span>
					<template #panel="{ close }">
						<div class="toolbar-panel py-1" role="listbox" aria-label="Sort by">
							<button
								v-for="option of SORT_OPTIONS"
								:key="option.value"
								type="button"
								role="option"
								class="toolbar-choice"
								:aria-selected="sortBy === option.value"
								@click="setSort(option.value, close)"
							>
								<Icon :name="CheckIcon" :size="13" :class="{ invisible: sortBy !== option.value }" />
								{{ option.label }}
							</button>
						</div>
					</template>
				</FilterRow>
			</div>

			<div class="toolbar-peek hidden lg:flex">
				<AgentPeekList
					title="Critical assets"
					tone="critical"
					:agents="criticalShown"
					class="toolbar-peek-critical"
					data-testid="agents-critical"
					@open="emit('click', $event)"
				>
					<template #extra>
						<span class="text-success">{{ criticalOnline }}</span>
						on · {{ criticalShown.length - criticalOnline }} off
					</template>
				</AgentPeekList>
				<AgentPeekList
					title="Online"
					tone="online"
					:agents="onlineShown"
					class="toolbar-peek-online"
					data-testid="agents-online"
					@open="emit('click', $event)"
				>
					<template #extra>last contact</template>
				</AgentPeekList>
			</div>

			<div v-if="incompleteCount" class="toolbar-incomplete" data-testid="agents-incomplete">
				{{ agentsText(incompleteCount) }} not fully checked for automatic tags
				<span class="inline-flex gap-3">
					<n-popover trigger="click" to="body" :style="{ maxWidth: '400px' }">
						<template #trigger>
							<n-button text size="tiny" type="primary">Why?</n-button>
						</template>
						<ul class="m-0 flex list-none flex-col gap-2 p-0 text-sm" data-testid="agents-incomplete-why">
							<li v-for="(count, state) of incomplete" :key="state">
								<strong>{{ count?.toLocaleString() }} · {{ INVENTORY_PROBLEMS[state].label }}</strong>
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
		</n-scrollbar>
	</n-card>
</template>

<script setup lang="ts">
// The Agents page's side panel (#1316 redesign): three labelled actions (Select, Sync, Import / Export), the
// search, how many agents are listed with a reset for the filters, one dense row per filter, then the
// critical assets and the online agents. The whole panel scrolls as one when the window is short.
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
	NCheckbox,
	NDropdown,
	NInput,
	NPopover,
	NScrollbar,
	NSpin,
	useMessage
} from "naive-ui"
import { computed, h, onBeforeMount, ref, toRefs } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter"
import { getApiErrorMessage } from "@/utils"
import {
	allTagFilterOptions,
	INVENTORY_PROBLEMS,
	limitTagFilter,
	TAG_FILTERS_MAX,
	tagFilterOptions
} from "./assetContext/assetContext"
import { agentsText, MAX_AGENTS } from "./bulkEdit/bulkEdit"
import AgentPeekList from "./toolbar/AgentPeekList.vue"
import CriticalityRow from "./toolbar/CriticalityRow.vue"
import FilterRow from "./toolbar/FilterRow.vue"
import {
	activeFilters,
	criticalOrder,
	isOnline,
	listSummary,
	onlineOrder,
	roleTagsSummary,
	SORT_LABELS
} from "./toolbar/toolbar"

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
	/** Kept for callers: the cards always carry their tick box. */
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
	assetOptions,
	incomplete
} = toRefs(props)

const customerCodes = defineModel<string[]>("customerCodes", { default: () => [] })
const criticality = defineModel<CriticalityFilterValue[]>("criticality", { default: () => [] })
const role = defineModel<string | null>("role", { default: null })
const tags = defineModel<string[]>("tags", { default: () => [] })
const sortBy = defineModel<AgentsSort>("sortBy", { default: "agent_id" })
/** List only the agents that weren't fully checked. */
const incompleteOnly = defineModel<boolean>("incompleteOnly", { default: false })
// Still a model for the page, which keeps it on: the cards always show their tick box.
defineModel<boolean>("selectionMode", { default: true, required: false })

const UncheckedIcon = "carbon:checkbox"
const CheckedIcon = "carbon:checkbox-checked"
const SyncIcon = "carbon:renew"
const ImportExportIcon = "carbon:arrows-vertical"
const ImportIcon = "carbon:download"
const ExportIcon = "carbon:upload"
const MenuIcon = "carbon:chevron-down"
const SearchIcon = "carbon:search"
const ClearIcon = "carbon:close"
const CheckIcon = "carbon:checkmark"
const EditIcon = "carbon:edit"
const DeleteIcon = "carbon:trash-can"
const SelectAllIcon = "carbon:checkbox-checked"

const SORT_OPTIONS: { label: string; value: AgentsSort }[] = [
	{ label: SORT_LABELS.agent_id, value: "agent_id" },
	{ label: SORT_LABELS.criticality, value: "criticality" }
]

const message = useMessage()
const { applyGlobalCustomerPrefill, onGlobalCustomerFilterChange } = useGlobalCustomerFilter()
const showSelectMenu = ref(false)
const showFileMenu = ref(false)
const customerSearch = ref("")
const tagSearch = ref("")

const tooManyToEdit = computed(() => (selectedCount.value ?? 0) > MAX_AGENTS)
const incompleteCount = computed(() => _sum(Object.values(incomplete.value ?? {})))

const textFilter = computed<string>({
	get() {
		return modelValue.value
	},
	set(value) {
		emit("update:modelValue", value)
	}
})

const filtersOn = computed(() =>
	activeFilters({
		search: textFilter.value,
		customerCodes: customerCodes.value,
		criticality: criticality.value,
		role: role.value,
		tags: tags.value,
		incompleteOnly: incompleteOnly.value
	})
)

const customerSummary = computed(() => listSummary(customerCodes.value))

const roleChoices = computed(() => [
	{ label: "Any", value: null as string | null },
	...(assetOptions.value?.roles ?? []).map(value => ({ label: value, value: value as string | null }))
])

const tagOptions = computed(() => limitTagFilter(allTagFilterOptions(assetOptions.value), tags.value))
const automaticTags = computed(() => new Set(tagFilterOptions(assetOptions.value?.automatic_tags ?? []).map(o => o.value)))
const tagsShown = computed(() => {
	const needle = tagSearch.value.trim().toLowerCase()
	return needle ? tagOptions.value.filter(option => option.label.toLowerCase().includes(needle)) : tagOptions.value
})

const criticalShown = computed(() => criticalOrder(agentsCritical.value ?? []))
const criticalOnline = computed(() => criticalShown.value.filter(isOnline).length)
const onlineShown = computed(() => onlineOrder(agentsOnline.value ?? []))

const loadingCustomersList = ref(false)
const customersList = ref<Customer[]>([])
const { width: winWidth } = useWindowSize()

const customersShown = computed(() => {
	const needle = customerSearch.value.trim().toLowerCase()
	if (!needle) return customersList.value
	return customersList.value.filter(
		c => c.customer_code.toLowerCase().includes(needle) || c.customer_name?.toLowerCase().includes(needle)
	)
})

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

/** A choice of the Select menu: the menu closes and the page acts. */
function pick(event: "select-all" | "bulk-edit" | "bulk-delete" | "clear-selection") {
	showSelectMenu.value = false
	if (event === "select-all") emit("select-all")
	else if (event === "bulk-edit") emit("bulk-edit")
	else if (event === "bulk-delete") emit("bulk-delete")
	else emit("clear-selection")
}

function pickFile(event: "import" | "export") {
	showFileMenu.value = false
	if (event === "import") emit("import")
	else emit("export")
}

function toggleCustomer(code: string) {
	customerCodes.value = customerCodes.value.includes(code)
		? customerCodes.value.filter(item => item !== code)
		: [...customerCodes.value, code]
}

function toggleTag(value: string) {
	tags.value = tags.value.includes(value) ? tags.value.filter(item => item !== value) : [...tags.value, value]
}

function clearRoleAndTags() {
	role.value = null
	tags.value = []
}

function setSort(value: AgentsSort, close: () => void) {
	sortBy.value = value
	close()
}

/** Every filter off and the search empty; the order stays. */
function resetFilters() {
	textFilter.value = ""
	customerCodes.value = []
	criticality.value = []
	clearRoleAndTags()
	incompleteOnly.value = false
}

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

<style lang="scss" scoped>
.agent-toolbar {
	.toolbar-scroll {
		flex: 1;
		min-height: 0;

		:deep(.toolbar-scroll-content) {
			display: flex;
			flex-direction: column;
			min-height: 100%;
		}
	}

	.toolbar-actions {
		display: flex;
		gap: 6px;
		padding: 10px;
		border-bottom: 1px solid var(--border-color);

		.toolbar-action {
			flex: 1 1 auto;
			min-width: 0;
			padding: 0 8px;
		}

		.toolbar-caret {
			margin-left: 4px;
			color: var(--fg-secondary-color);
		}
	}

	.toolbar-search {
		display: flex;
		align-items: center;
		gap: 8px;
		height: 40px;
		padding: 0 10px 0 14px;
		border-bottom: 1px solid var(--border-color);
		transition: background-color 0.12s var(--bezier-ease);

		.toolbar-search-icon {
			flex: none;
			color: var(--fg-secondary-color);
		}

		input {
			flex: 1;
			min-width: 0;
			border: 0;
			outline: 0;
			background: transparent;
			color: var(--fg-default-color);
			font: inherit;
			font-size: 13px;

			&::placeholder {
				color: var(--fg-tertiary-color);
			}
		}

		.toolbar-search-clear {
			all: unset;
			display: inline-flex;
			flex: none;
			align-items: center;
			justify-content: center;
			width: 20px;
			height: 20px;
			border-radius: var(--border-radius-small);
			color: var(--fg-secondary-color);
			cursor: pointer;

			&:hover {
				background-color: var(--hover-color);
				color: var(--fg-default-color);
			}

			&:focus-visible {
				outline: 2px solid var(--primary-color);
			}
		}

		&:focus-within,
		&.filled {
			background-color: var(--bg-secondary-color);

			.toolbar-search-icon {
				color: var(--fg-default-color);
			}
		}
	}

	.toolbar-count {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
		height: 40px;
		padding: 0 10px 0 14px;
		font-size: 12px;
		color: var(--fg-secondary-color);

		strong {
			font-weight: 500;
			color: var(--fg-default-color);
		}

		.toolbar-reset {
			color: var(--fg-secondary-color);

			&:hover {
				color: var(--fg-default-color);
			}
		}
	}

	.toolbar-filters {
		padding-bottom: 6px;
		border-bottom: 1px solid var(--border-color);
	}

	.toolbar-badge {
		flex: none;
		padding: 0 5px;
		border-radius: 3px;
		background-color: var(--border-color);
		font-family: var(--font-family-mono);
		font-size: 10px;
		color: var(--fg-default-color);
	}

	.toolbar-peek {
		flex-direction: column;

		.toolbar-peek-critical {
			border-bottom: 1px solid var(--border-color);
		}
	}

	.toolbar-incomplete {
		margin-top: auto;
		padding: 8px 14px;
		border-top: 1px solid var(--border-color);
		background-color: var(--bg-secondary-color);
		font-size: 11.5px;
		color: var(--fg-secondary-color);
	}
}

.select-menu {
	display: flex;
	flex-direction: column;
	width: 250px;
	padding-bottom: 4px;

	.select-menu-head {
		display: flex;
		justify-content: space-between;
		padding: 10px 12px 4px;
		font-family: var(--font-family-mono);
		font-size: 10px;
		letter-spacing: 0.1em;
		text-transform: uppercase;
		color: var(--fg-secondary-color);

		&.bordered {
			margin-top: 4px;
			border-top: 1px solid var(--border-color);
		}
	}

	.select-menu-item {
		all: unset;
		box-sizing: border-box;
		display: flex;
		align-items: center;
		gap: 10px;
		width: 100%;
		min-height: 30px;
		padding: 0 12px;
		font-size: 12.5px;
		color: var(--fg-default-color);
		cursor: pointer;

		:deep(.iconify),
		& > :first-child {
			flex: none;
			color: var(--fg-secondary-color);
		}

		.select-menu-hint {
			margin-left: auto;
			font-size: 11px;
			color: var(--fg-tertiary-color);
		}

		&:hover:not(:disabled),
		&:focus-visible {
			background-color: var(--hover-color);
		}

		&.danger {
			color: var(--error-color);

			& > :first-child {
				color: var(--error-color);
			}
		}

		&:disabled {
			opacity: 0.45;
			cursor: not-allowed;
		}
	}

	.select-menu-note {
		margin: 2px 12px 6px;
		font-size: 11.5px;
		line-height: 1.4;
		color: var(--fg-secondary-color);
	}
}

.toolbar-panel {
	display: flex;
	flex-direction: column;

	.toolbar-panel-search {
		margin: 10px 12px 6px;
		width: auto;
	}

	.toolbar-panel-title {
		display: flex;
		justify-content: space-between;
		padding: 10px 12px 4px;
		font-family: var(--font-family-mono);
		font-size: 10px;
		letter-spacing: 0.1em;
		text-transform: uppercase;
		color: var(--fg-secondary-color);

		&.border-t {
			border-top: 1px solid var(--border-color);
		}
	}

	.toolbar-panel-empty {
		margin: 8px 12px;
		font-size: 12px;
		color: var(--fg-secondary-color);
	}

	.toolbar-panel-footer {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 8px 12px;
		border-top: 1px solid var(--border-color);
		background-color: var(--bg-secondary-color);
		font-size: 11.5px;
		color: var(--fg-secondary-color);
	}
}

.toolbar-option {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	min-height: 30px;
	padding: 0 12px;

	&:hover {
		background-color: var(--hover-color);
	}

	.toolbar-option-only {
		visibility: hidden;
	}

	&:hover .toolbar-option-only,
	.toolbar-option-only:focus-visible {
		visibility: visible;
	}
}

.toolbar-choice {
	all: unset;
	box-sizing: border-box;
	display: flex;
	align-items: center;
	gap: 8px;
	width: 100%;
	min-height: 30px;
	padding: 0 12px;
	font-size: 12.5px;
	cursor: pointer;

	&:hover,
	&:focus-visible {
		background-color: var(--hover-color);
	}
}

.toolbar-radio {
	width: 12px;
	height: 12px;
	flex: none;
	box-sizing: border-box;
	border: 1px solid var(--fg-tertiary-color);
	border-radius: 50%;

	&.on {
		border: 4px solid var(--primary-color);
	}
}
</style>
