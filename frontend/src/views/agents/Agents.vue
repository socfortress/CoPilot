<template>
	<div class="page page-wrapped page-without-footer flex flex-col">
		<div class="wrapper flex grow gap-4">
			<div class="sidebar p-px lg:w-90 lg:flex-none">
				<AgentToolbar
					v-model="textFilter"
					v-model:customer-codes="customerCodesFilter"
					v-model:criticality="criticalityFilter"
					v-model:role="roleFilter"
					v-model:tags="tagsFilter"
					v-model:sort-by="sortBy"
					v-model:incomplete-only="incompleteOnly"
					:asset-options
					:incomplete
					:syncing="loadingSync"
					:agents-length="agents.length"
					:agents-filtered-length="agentsFiltered.length"
					:agents-critical
					:agents-online
					hide-selection-switch
					:selection-mode
					:selected-count="selectedAgents.length"
					:can-select-all
					:can-export
					:exporting
					@run="runCommand($event)"
					@click="routeAgent($event.agent_id).navigate()"
					@bulk-edit="showBulkEditModal = true"
					@bulk-delete="showBulkDeleteModal = true"
					@import="showImportModal = true"
					@export="exportAgents()"
					@update:selection-mode="selectionMode = $event"
					@select-all="selectAll"
					@clear-selection="clearSelection"
				/>
			</div>
			<div class="main flex grow flex-col overflow-hidden">
				<n-spin class="flex h-full w-full flex-col overflow-hidden" :show="loadingAgents">
					<n-scrollbar class="grow">
						<div class="agents-list flex grow flex-col gap-3 p-px">
							<template v-if="agentsFiltered.length">
								<AgentCard
									v-for="agent in itemsPaginated"
									:key="summaryKey(agent)"
									:agent
									:selectable="selectionMode"
									:selected="selection.has(summaryKey(agent))"
									:asset-summary="summaries.get(summaryKey(agent))"
									:show-inventory="incompleteOnly"
									show-actions
									hoverable
									clickable
									class="item-appear item-appear-bottom item-appear-005"
									@delete="getAgents()"
									@click="handleAgentClick(agent)"
									@toggle-selection="toggleAgentSelection(agent)"
								/>
							</template>
							<template v-else>
								<n-empty
									v-if="!loadingAgents"
									description="No items found"
									class="h-48 justify-center"
								/>
							</template>
						</div>
					</n-scrollbar>
				</n-spin>

				<div class="pagination-wrapper">
					<n-pagination v-model:page="page" :page-size :page-slot="5" :item-count="agentsFiltered.length" />
				</div>
			</div>
		</div>

		<BulkEditModal
			v-model:show="showBulkEditModal"
			:agents="selectedAgents"
			@remove="removeFromSelection"
			@updated="onBulkComplete"
		/>

		<AssetImportModal
			v-model:show="showImportModal"
			:customer="customerCodesFilter.length === 1 ? customerCodesFilter[0] : null"
			@updated="getAgents()"
		/>

		<!-- Bulk Delete Modal -->
		<BulkDeleteModal
			v-model:show="showBulkDeleteModal"
			:selected-agents
			:customers="uniqueCustomers"
			@remove-selection="removeFromSelection"
			@deleted="onBulkComplete"
		/>
	</div>
</template>

<script setup lang="ts">
import type { AgentsSort, CriticalityFilterValue } from "@/components/agents/assetContext/criticality"
import type { Agent, AssetContextOptions, AssetContextSummary } from "@/types/agents"
import type { ApiError } from "@/types/common"
import axios from "axios"
import { saveAs } from "file-saver"
import _countBy from "lodash/countBy"
import _debounce from "lodash/debounce"
import _split from "lodash/split"
import { NEmpty, NPagination, NScrollbar, NSpin, useMessage } from "naive-ui"
import { computed, onBeforeUnmount, ref, watch } from "vue"
import Api from "@/api"
import AgentCard from "@/components/agents/AgentCard.vue"
import { agentsCsv, exportFileName } from "@/components/agents/agentsExport/agentsExport"
import AgentToolbar from "@/components/agents/AgentToolbar.vue"
import { summariesByAgent, summaryKey } from "@/components/agents/assetContext/assetContext"
import { sortAgents } from "@/components/agents/assetContext/criticality"
import AssetImportModal from "@/components/agents/assetImport/AssetImportModal.vue"
import BulkDeleteModal from "@/components/agents/BulkDeleteModal.vue"
import { agentsText } from "@/components/agents/bulkEdit/bulkEdit"
import BulkEditModal from "@/components/agents/bulkEdit/BulkEditModal.vue"
import { matchesSearch } from "@/components/agents/utils"
import { useNavigation } from "@/composables/useNavigation"
import { AgentStatus } from "@/types/agents"
import { getApiErrorMessage } from "@/utils"

const message = useMessage()
const { routeAgent } = useNavigation()
const loadingAgents = ref(false)
const loadingSync = ref(false)
const agents = ref<Agent[]>([])
const customerCodesFilter = ref<string[]>([])
// Asset context (#1410): criticality, role and tags filter on the server, the order is the page's.
const criticalityFilter = ref<CriticalityFilterValue[]>([])
const roleFilter = ref<string | null>(null)
const tagsFilter = ref<string[]>([])
const sortBy = ref<AgentsSort>("agent_id")
const assetOptions = ref<AssetContextOptions | null>(null)
const summaries = ref(new Map<string, AssetContextSummary>())
// The agents of these customers that couldn't be fully checked for automatic tags (#1434), by the reason.
const incomplete = computed(() => _countBy([...summaries.value.values()].flatMap(summary => summary.inventory ?? [])))
const incompleteOnly = ref(false)
const textFilter = ref("")
const page = ref(1)
const pageSize = ref(20)

// Selection mode state. An agent id is unique per Wazuh manager only (#1414): two customers' agents, or
// a stale row beside a new one, can carry the same one, so an agent is its customer, id and host name.
const selectionMode = ref(true)
const selection = ref(new Map<string, Agent>())
const selectedAgents = computed(() => [...selection.value.values()])
const showBulkEditModal = ref(false)
const showBulkDeleteModal = ref(false)
const showImportModal = ref(false)
const exporting = ref(false)

const textFilterDebounced = ref("")
let abortController: AbortController | null = null

const update = _debounce(value => {
	textFilterDebounced.value = value
}, 100)

watch(textFilter, val => {
	update(val)
})

// Every filter change (text search, Customer select, asset context) and a new order restart the list
// from the first page, otherwise a narrower result set leaves the user on a page that no longer exists.
watch(
	[textFilterDebounced, customerCodesFilter, criticalityFilter, roleFilter, tagsFilter, sortBy, incompleteOnly],
	() => {
		page.value = 1
	}
)

// A tag filter leaves out the agents nobody could check, which are the ones to show here.
watch(incompleteOnly, only => {
	if (only && tagsFilter.value.length) tagsFilter.value = []
})

// None left: the toolbar no longer offers the switch back.
watch(incomplete, counts => {
	if (!Object.keys(counts).length) incompleteOnly.value = false
})

const agentsFiltered = computed(() => {
	const matching = agents.value.filter(
		agent =>
			matchesSearch(agent, textFilterDebounced.value) &&
			(!incompleteOnly.value || summaries.value.get(summaryKey(agent))?.inventory)
	)
	return sortAgents(matching, sortBy.value)
})

const itemsPaginated = computed(() => {
	const from = (page.value - 1) * pageSize.value
	const to = page.value * pageSize.value

	return agentsFiltered.value.slice(from, to)
})

const agentsCritical = computed(() => {
	return agents.value.filter(({ criticality }) => criticality === "Critical")
})

const agentsOnline = computed(() => {
	return agents.value.filter(({ wazuh_agent_status }) => wazuh_agent_status === AgentStatus.Active)
})

// Get unique customer codes for filter dropdown
const uniqueCustomers = computed(() => {
	const codes = new Set(agents.value.map(a => a.customer_code).filter(Boolean))
	return [...codes] as string[]
})

// While the list is read again, what it shows isn't what the filters match.
const canSelectAll = computed(
	() => !loadingAgents.value && agentsFiltered.value.some(agent => !selection.value.has(summaryKey(agent)))
)
const canExport = computed(() => !loadingAgents.value && agentsFiltered.value.length > 0)

function toggleAgentSelection(agent: Agent) {
	if (!selection.value.delete(summaryKey(agent))) selection.value.set(summaryKey(agent), agent)
}

/** Every agent the filters and the search match, on all pages, added to what is selected. */
function selectAll() {
	selection.value = new Map(
		[...selectedAgents.value, ...agentsFiltered.value].map(agent => [summaryKey(agent), agent])
	)
}

function removeFromSelection(agent: Agent) {
	selection.value.delete(summaryKey(agent))
}

function clearSelection() {
	selection.value.clear()
}

function handleAgentClick(agent: Agent) {
	routeAgent(agent.agent_id).navigate()
}

function onBulkComplete() {
	clearSelection()
	getAgents()
}

/**
 * Every agent the search and filters match, on all pages, in the page's order, as a CSV (#1440). Their roles
 * and tags are read again for it: the cards' copy is an extra that a failed read leaves empty, and a list
 * written from it would say those agents have none.
 */
async function exportAgents() {
	const listed = agentsFiltered.value
	const codes = [...customerCodesFilter.value]
	if (!listed.length || exporting.value) return
	exporting.value = true
	let contexts: Map<string, AssetContextSummary>
	try {
		contexts = summariesByAgent((await Api.agents.getAssetContextSummaries(codes)).data.summaries || [])
	} catch {
		message.error("Couldn't read the agents' roles and tags, so nothing was exported: try again")
		return
	} finally {
		exporting.value = false
	}
	saveAs(new Blob([agentsCsv(listed, contexts)], { type: "text/csv;charset=utf-8" }), exportFileName(codes))
	message.success(`Exported ${agentsText(listed.length)}`)
}

function runCommand(command: string) {
	if (command === "sync-agents") {
		syncAgents()
	} else if (_split(command, ":").length) {
		syncVulnerabilities(_split(command, ":")[1] ?? "")
	}
}

function cancelGetAgents() {
	abortController?.abort()
}

function getAgents() {
	cancelGetAgents()
	loadingAgents.value = true

	abortController = new AbortController()
	const signal = abortController.signal

	Api.agents
		.getAgents(
			{
				customerCodes: customerCodesFilter.value,
				criticality: criticalityFilter.value,
				role: roleFilter.value ?? undefined,
				tags: tagsFilter.value
			},
			signal
		)
		.then(res => {
			if (res.data.success) {
				agents.value = res.data.agents || []
			} else {
				message.error(res.data?.message || "An error occurred. Please try again later.")
			}
			loadingAgents.value = false
		})
		.catch(err => {
			if (!axios.isCancel(err)) {
				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
				loadingAgents.value = false
			}
		})

	getAssetContext(signal)
}

/** The cards' roles and tags, and the filters' choices: only extras, so a failure leaves them out. */
function getAssetContext(signal: AbortSignal) {
	const codes = customerCodesFilter.value

	Api.agents
		.getAssetContextSummaries(codes, signal)
		.then(res => {
			summaries.value = summariesByAgent(res.data.summaries || [])
		})
		.catch(() => {})

	Api.agents
		.getAssetContextOptions(codes, signal)
		.then(res => {
			assetOptions.value = res.data
		})
		.catch(() => {})
}

function syncAgents() {
	loadingSync.value = true

	Api.agents
		.syncAgents()
		.then(res => {
			if (res.data.success) {
				message.success("Agents Synced Successfully")
				getAgents()
			} else {
				message.error("An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			if (err.response?.status === 401) {
				message.error(getApiErrorMessage(err as ApiError) || "Sync returned Unauthorized.")
			} else {
				message.error(getApiErrorMessage(err as ApiError) || "Failed to Sync Agents")
			}
		})
		.finally(() => {
			loadingSync.value = false
		})
}

function syncVulnerabilities(customerCode: string) {
	loadingSync.value = true

	Api.agents
		.syncVulnerabilities(customerCode)
		.then(res => {
			if (res.data.success) {
				message.success("Agent vulnerabilities synced successfully")
				getAgents()
			} else {
				message.error("An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			if (err.response?.status === 401) {
				message.error(getApiErrorMessage(err as ApiError) || "Sync returned Unauthorized.")
			} else {
				message.error(getApiErrorMessage(err as ApiError) || "Failed to Sync Agents")
			}
		})
		.finally(() => {
			loadingSync.value = false
		})
}
watch(
	[customerCodesFilter, criticalityFilter, roleFilter, tagsFilter],
	() => {
		getAgents()
	},
	{ immediate: true }
)

onBeforeUnmount(() => {
	cancelGetAgents()
})
</script>

<style lang="scss" scoped>
.page {
	container-type: inline-size;

	.wrapper {
		position: relative;
		height: 100%;
		overflow: hidden;

		@media (max-width: 1023px) {
			flex-direction: column;
		}

		.sidebar {
			.agent-toolbar {
				height: 100%;
			}
		}

		:deep() {
			.n-spin-content {
				overflow: hidden;
				max-height: 100%;
			}
		}

		.main {
			position: relative;
			border-radius: var(--border-radius);

			:deep() {
				.n-scrollbar > .n-scrollbar-rail.n-scrollbar-rail--vertical {
					right: 0;
					bottom: 50px;
				}
			}

			.pagination-wrapper {
				--size: 10px;
				position: absolute;
				bottom: 0;
				right: 0;
				background-color: var(--bg-body-color);
				padding-left: var(--size);
				padding-top: var(--size);
				border-top-left-radius: var(--size);

				&::before,
				&::after {
					content: "";
					position: absolute;
					width: var(--size);
					height: var(--size);
					left: calc(var(--size) * -1);
					display: block;
					bottom: 0px;
					z-index: 1;
					background-image: radial-gradient(
						circle at 0 0,
						rgba(0, 0, 0, 0) calc(var(--size) - 1px),
						var(--bg-body-color) calc(var(--size) + 0px)
					);
				}

				&::after {
					bottom: initial;
					left: initial;
					top: calc(var(--size) * -1);
					right: 0;
				}
			}
		}

		.agents-list {
			width: 100%;

			.item-appear {
				&:last-child {
					margin-bottom: 50px;
				}
			}
		}
	}
}
</style>
