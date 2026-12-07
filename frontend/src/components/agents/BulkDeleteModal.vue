<template>
	<n-modal
		v-model:show="showModal"
		preset="card"
		title="Bulk Delete Agents"
		class="max-w-160!"
		:closable="!loading"
		:mask-closable="!loading"
		:close-on-esc="!loading"
	>
		<n-tabs v-model:value="activeTab" type="line">
			<n-tab-pane name="selection" tab="By Selection">
				<div class="tab-content">
					<n-alert v-if="!selectedAgents.length" type="warning" class="mb-4">
						No agents selected. Please select agents from the list first.
					</n-alert>
					<template v-else>
						<p class="mb-4">
							You are about to delete
							<strong>{{ selectedAgents.length }}</strong>
							selected agent(s).
						</p>
						<n-spin :show="loading">
							<SelectedAgents :agents="selectedAgents" @remove="emit('remove-selection', $event)" />
						</n-spin>
					</template>
				</div>
			</n-tab-pane>

			<n-tab-pane name="filter" tab="By Filter">
				<div class="tab-content">
					<n-form :model="filterForm" label-placement="top">
						<n-alert type="info" class="mb-4">
							At least one filter must be specified. This will delete all matching agents.
						</n-alert>

						<n-form-item label="Customer Code" path="customer_code">
							<n-select
								v-model:value="filterForm.customer_code"
								:options="customerOptions"
								placeholder="Select customer (optional)"
								clearable
								filterable
							/>
						</n-form-item>

						<n-form-item label="Agent Status" path="status">
							<n-select
								v-model:value="filterForm.status"
								:options="statusOptions"
								placeholder="Select status (optional)"
								clearable
							/>
						</n-form-item>

						<n-form-item label="Disconnected Days" path="disconnected_days">
							<n-input-number
								v-model:value="filterForm.disconnected_days"
								:min="1"
								:max="365"
								placeholder="Agents disconnected for more than X days"
								clearable
								class="w-full"
							/>
						</n-form-item>
					</n-form>
				</div>
			</n-tab-pane>
		</n-tabs>

		<template #footer>
			<n-space justify="end" align="center">
				<template v-if="progress">
					<span class="text-secondary text-sm" data-testid="bulk-delete-progress">{{ progress }}</span>
					<n-button :disabled="stopping" data-testid="bulk-delete-stop" @click="stopping = true">
						{{ stopping ? "Stopping…" : "Stop" }}
					</n-button>
				</template>
				<n-button v-else :disabled="loading" @click="closeModal">Cancel</n-button>
				<n-button type="error" :loading :disabled="!canDelete" @click="confirmDelete">
					<template #icon>
						<Icon :name="DeleteIcon" />
					</template>
					Delete Agents
				</n-button>
			</n-space>
		</template>
	</n-modal>

	<!-- Confirmation Dialog -->
	<n-modal v-model:show="showConfirmDialog" preset="dialog" type="warning" title="Confirm Bulk Deletion">
		<template #default>
			<div class="flex flex-col gap-4">
				<p>Are you sure you want to delete these agents?</p>

				<n-alert type="error" :bordered="false">This action cannot be undone.</n-alert>

				<CardEntity v-if="activeTab === 'filter'" embedded status="warning">
					<template #headerMain>
						<span class="text-tertiary text-xs font-medium tracking-wide uppercase">Active Filters</span>
					</template>
					<template #default>
						<div class="flex flex-wrap gap-2">
							<Badge
								v-for="item in confirmFilterItems"
								:key="item.label"
								type="splitted"
								bright
								class="text-default"
							>
								<template #label>{{ item.label }}</template>
								<template #value>{{ item.value }}</template>
							</Badge>
						</div>
						<p class="text-secondary mt-3 text-sm">All agents matching these filters will be deleted.</p>
					</template>
				</CardEntity>

				<template v-else>
					<CardKV color="danger">
						<template #key>Agents selected</template>
						<template #value>{{ selectedAgents.length }}</template>
					</CardKV>

					<label for="bulk-delete-typed" class="text-default text-sm">
						To confirm, type the number of agents to delete:
						<strong>{{ selectedAgents.length }}</strong>
					</label>
					<n-input
						v-model:value="typed"
						:status="typed && !confirmed ? 'error' : undefined"
						:placeholder="String(selectedAgents.length)"
						:input-props="{ id: 'bulk-delete-typed', inputmode: 'numeric', autocomplete: 'off' }"
						data-testid="bulk-delete-typed"
						@keyup.enter="executeDelete()"
					/>
				</template>
			</div>
		</template>
		<template #action>
			<n-button @click="showConfirmDialog = false">Cancel</n-button>
			<n-button type="error" :loading :disabled="!confirmed" @click="executeDelete">Confirm Delete</n-button>
		</template>
	</n-modal>

	<!-- Results Modal -->
	<n-modal v-model:show="showResultsModal" preset="card" title="Deletion Results" class="max-w-140!">
		<div v-if="deleteResults" class="flex flex-col gap-4">
			<n-alert :type="deleteResults.success ? 'success' : 'warning'">
				{{ deleteResults.message }}
			</n-alert>

			<CardStatsBars
				v-if="deleteResults.total_requested > 0"
				title="Outcome"
				embedded
				:values="outcomeBarValues"
				show-zero-items
			/>

			<section v-if="deleteResults.results.length > 0">
				<h4 class="text-tertiary mb-3 text-xs font-medium tracking-wide uppercase">Deletion Details</h4>
				<n-scrollbar class="max-h-50">
					<div class="flex flex-col gap-2 pr-3">
						<CardEntity
							v-for="(result, index) in deleteResults.results"
							:key="index"
							embedded
							:status="result.success ? 'success' : 'error'"
						>
							<template #headerMain>
								<div class="flex flex-wrap items-center gap-2">
									<span>
										ID:
										<span class="text-default font-mono text-sm">{{ result.agent_id }}</span>
									</span>
									<span v-if="result.hostname" class="text-default text-sm">
										{{ result.hostname }}
									</span>
									<span v-if="result.customer_code" class="text-secondary text-xs">
										{{ result.customer_code }}
									</span>
								</div>
							</template>
							<template #headerExtra>
								<Badge
									type="splitted"
									bright
									class="text-default uppercase"
									size="small"
									:color="result.success ? 'success' : 'danger'"
								>
									<template #label>{{ result.success ? "Deleted" : "Failed" }}</template>
								</Badge>
							</template>
							<template #default>
								<div class="text-sm">{{ result.message }}</div>
							</template>
						</CardEntity>
					</div>
				</n-scrollbar>
			</section>
		</div>
		<template #footer>
			<n-space justify="end">
				<n-button @click="closeResultsModal">Close</n-button>
			</n-space>
		</template>
	</n-modal>
</template>

<script setup lang="ts">
import type { ItemProps } from "@/components/common/cards/CardStatsBars.vue"
import type { Agent, BulkDeleteAgentResult, BulkDeleteAgentsResponse, BulkDeleteFilterRequest } from "@/types/agents"
import type { ApiError } from "@/types/common"
import type { FlaskBaseResponse } from "@/types/flask"
import {
	NAlert,
	NButton,
	NForm,
	NFormItem,
	NInput,
	NInputNumber,
	NModal,
	NScrollbar,
	NSelect,
	NSpace,
	NSpin,
	NTabPane,
	NTabs,
	useMessage
} from "naive-ui"
import { computed, ref, watch } from "vue"
import Api from "@/api"
import Badge from "@/components/common/Badge.vue"
import CardEntity from "@/components/common/cards/CardEntity.vue"
import CardKV from "@/components/common/cards/CardKV.vue"
import CardStatsBars from "@/components/common/cards/CardStatsBars.vue"
import Icon from "@/components/common/Icon.vue"
import { chunk, confirmationMatches, DELETE_CHUNK_SIZE } from "@/components/customers/healthcheck/unhealthyDelete"
import { getApiErrorMessage } from "@/utils"
import { agentsText } from "./bulkEdit/bulkEdit"
import SelectedAgents from "./SelectedAgents.vue"

const props = defineProps<{
	show: boolean
	selectedAgents: Agent[]
	customers: string[]
}>()

const emit = defineEmits<{
	(e: "update:show", value: boolean): void
	(e: "remove-selection", agent: Agent): void
	(e: "deleted"): void
}>()

const message = useMessage()
const DeleteIcon = "carbon:trash-can"

const showModal = computed({
	get: () => props.show,
	set: value => emit("update:show", value)
})

const activeTab = ref<"selection" | "filter">("selection")
const loading = ref(false)
const showConfirmDialog = ref(false)
const showResultsModal = ref(false)
const deleteResults = ref<(FlaskBaseResponse & BulkDeleteAgentsResponse) | null>(null)
/** The count typed to confirm deleting the selection. */
const typed = ref("")
/** How far deleting the selection is; empty when it isn't running. */
const progress = ref("")
const stopping = ref(false)

const confirmed = computed(
	() => activeTab.value === "filter" || confirmationMatches(typed.value, props.selectedAgents.length)
)

const filterForm = ref<BulkDeleteFilterRequest>({
	customer_code: undefined,
	status: undefined,
	disconnected_days: undefined
})

const customerOptions = computed(() => {
	return props.customers.map(code => ({ label: code, value: code }))
})

const statusOptions = [
	{ label: "Disconnected", value: "disconnected" },
	{ label: "Never Connected", value: "never_connected" },
	{ label: "Active", value: "active" }
]

const hasFilters = computed(() => {
	return filterForm.value.customer_code || filterForm.value.status || filterForm.value.disconnected_days
})

const canDelete = computed(() => {
	if (activeTab.value === "selection") {
		return props.selectedAgents.length > 0
	}
	return hasFilters.value
})

const confirmFilterItems = computed(() => {
	const items: { label: string; value: string }[] = []

	if (filterForm.value.customer_code) {
		items.push({ label: "Customer", value: filterForm.value.customer_code })
	}

	if (filterForm.value.status) {
		const statusLabel =
			statusOptions.find(option => option.value === filterForm.value.status)?.label ?? filterForm.value.status
		items.push({ label: "Status", value: statusLabel })
	}

	if (filterForm.value.disconnected_days) {
		items.push({ label: "Disconnected", value: `${filterForm.value.disconnected_days}+ days` })
	}

	return items
})

const outcomeBarValues = computed<ItemProps[]>(() => {
	if (!deleteResults.value) return []

	return [
		{
			label: "Requested",
			value: deleteResults.value.total_requested,
			isTotal: true
		},
		{
			label: "Successful",
			value: deleteResults.value.successful_deletions,
			status: "success"
		},
		{
			label: "Failed",
			value: deleteResults.value.failed_deletions,
			status: "error"
		}
	]
})

function closeModal() {
	showModal.value = false
}

function closeResultsModal() {
	showResultsModal.value = false
	deleteResults.value = null
}

function confirmDelete() {
	typed.value = ""
	showConfirmDialog.value = true
}

/**
 * Deletes the selection in small parts, one at a time: "Select all" can select thousands, and one request
 * for them all would outlast the proxy's timeout. A part that fails ends the run; the rest is never sent.
 */
async function deleteSelection() {
	// Each agent by its id, customer and host name: an id is unique per Wazuh manager only (#1414).
	const agents = props.selectedAgents.map(({ agent_id, customer_code, hostname }) => ({
		agent_id,
		customer_code,
		hostname
	}))
	const results: BulkDeleteAgentResult[] = []
	let failure = ""
	stopping.value = false
	for (const part of chunk(agents, DELETE_CHUNK_SIZE)) {
		if (stopping.value) break
		progress.value = `${results.length.toLocaleString()} of ${agentsText(agents.length)} done`
		try {
			results.push(...(await Api.agents.bulkDeleteAgents(part)).data.results)
		} catch (err) {
			if (!results.length) throw err
			failure = `, then a request failed: ${getApiErrorMessage(err as ApiError)}`
			break
		}
	}
	const deleted = results.filter(result => result.success).length
	return {
		success: deleted === agents.length,
		message: `${deleted.toLocaleString()} of ${agentsText(agents.length)} deleted${failure}`,
		total_requested: agents.length,
		successful_deletions: deleted,
		failed_deletions: results.length - deleted,
		results
	}
}

async function executeDelete() {
	if (!confirmed.value) return
	showConfirmDialog.value = false
	loading.value = true
	deleteResults.value = null

	try {
		const outcome =
			activeTab.value === "selection"
				? await deleteSelection()
				: (await Api.agents.bulkDeleteAgentsByFilter(filterForm.value)).data

		deleteResults.value = outcome
		showModal.value = false

		if (outcome.success) {
			message.success(outcome.message)
		} else {
			message.warning(outcome.message)
		}
		if (outcome.successful_deletions) emit("deleted")

		showResultsModal.value = true
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Failed to delete agents")
	} finally {
		loading.value = false
		progress.value = ""
	}
}

// Reset form when modal closes
watch(showModal, newVal => {
	if (!newVal) {
		filterForm.value = {
			customer_code: undefined,
			status: undefined,
			disconnected_days: undefined
		}
	}
})

// Switch to selection tab if agents are selected
watch(
	() => props.selectedAgents.length,
	len => {
		if (len > 0) {
			activeTab.value = "selection"
		} else {
			activeTab.value = "filter"
		}
	},
	{ immediate: true }
)
</script>
