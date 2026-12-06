<template>
	<n-modal v-model:show="showModal" preset="card" title="Bulk Delete Agents" class="max-w-160!">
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
						<n-scrollbar class="mb-4 max-h-50">
							<div class="flex flex-wrap gap-2">
								<n-tag
									v-for="agent in selectedAgents"
									:key="summaryKey(agent)"
									closable
									@close="$emit('remove-selection', agent)"
								>
									{{ agent.hostname }} ({{ agent.agent_id }})
								</n-tag>
							</div>
						</n-scrollbar>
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
			<n-space justify="end">
				<n-button @click="closeModal">Cancel</n-button>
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

					<n-scrollbar v-if="selectedAgents.length" class="max-h-30">
						<div class="flex flex-col gap-2 pr-2">
							<CardEntity
								v-for="agent in selectedAgents"
								:key="summaryKey(agent)"
								embedded
								size="small"
								status="error"
							>
								<template #headerMain>
									<span class="text-default text-sm">{{ agent.hostname }}</span>
								</template>
								<template #headerExtra>
									<Badge type="splitted" bright size="small" class="text-default font-mono">
										<template #label>ID</template>
										<template #value>{{ agent.agent_id }}</template>
									</Badge>
								</template>
							</CardEntity>
						</div>
					</n-scrollbar>
				</template>
			</div>
		</template>
		<template #action>
			<n-button @click="showConfirmDialog = false">Cancel</n-button>
			<n-button type="error" :loading @click="executeDelete">Confirm Delete</n-button>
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
									<span v-if="result.hostname" class="text-default text-sm">{{ result.hostname }}</span>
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
import type { Agent, BulkDeleteAgentsResponse, BulkDeleteFilterRequest } from "@/types/agents"
import type { ApiError } from "@/types/common"
import type { FlaskBaseResponse } from "@/types/flask"
import {
	NAlert,
	NButton,
	NForm,
	NFormItem,
	NInputNumber,
	NModal,
	NScrollbar,
	NSelect,
	NSpace,
	NTabPane,
	NTabs,
	NTag,
	useMessage
} from "naive-ui"
import { computed, ref, watch } from "vue"
import Api from "@/api"
import { summaryKey } from "@/components/agents/assetContext/assetContext"
import Badge from "@/components/common/Badge.vue"
import CardEntity from "@/components/common/cards/CardEntity.vue"
import CardKV from "@/components/common/cards/CardKV.vue"
import CardStatsBars from "@/components/common/cards/CardStatsBars.vue"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"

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
	showConfirmDialog.value = true
}

async function executeDelete() {
	showConfirmDialog.value = false
	loading.value = true
	deleteResults.value = null

	try {
		let response
		if (activeTab.value === "selection") {
			// Each agent by its id, customer and host name: an id is unique per Wazuh manager only (#1414).
			const agents = props.selectedAgents.map(({ agent_id, customer_code, hostname }) => ({
				agent_id,
				customer_code,
				hostname
			}))
			response = await Api.agents.bulkDeleteAgents(agents)
		} else {
			response = await Api.agents.bulkDeleteAgentsByFilter(filterForm.value)
		}

		deleteResults.value = response.data
		showModal.value = false

		if (response.data.success) {
			message.success(response.data.message)
			emit("deleted")
		} else {
			message.warning(response.data.message)
		}

		showResultsModal.value = true
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Failed to delete agents")
	} finally {
		loading.value = false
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
