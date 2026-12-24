<template>
	<div class="flex flex-col gap-4">
		<div class="flex items-center justify-between gap-4">
			<div class="text-secondary text-sm">
				Recent notification dispatches for this customer (newest first, capped at 100).
			</div>
			<n-button size="small" :disabled="loading" @click="refreshList()">
				<template #icon>
					<Icon :name="RefreshIcon" :size="14" />
				</template>
				Refresh
			</n-button>
		</div>

		<n-spin :show="loading">
			<div class="min-h-52">
				<CustomerTabEmpty
					v-if="!loading && !entries.length"
					icon="carbon:catalog"
					eyebrow="Nothing sent yet"
					title="No dispatches yet"
					description="Every notification a route sends for this customer is logged here, delivered or not, with its status, latency and the error when it failed. It fills up as soon as a route fires."
				/>

				<n-data-table
					v-else-if="entries.length"
					:columns
					:data="entries"
					:scroll-x="1060"
					size="small"
					:row-key="(r: DispatchLogEntry) => r.id"
				/>
			</div>
		</n-spin>
	</div>
</template>

<script setup lang="ts">
import type { DataTableColumns } from "naive-ui"
import type {
	NotificationDispatchLogEntry as DispatchLogEntry,
	NotificationEntityType,
	NotificationTrigger
} from "@/types/notifications"
import { NButton, NDataTable, NSpin, useMessage } from "naive-ui"
import { computed, h, onBeforeMount, ref } from "vue"
import Api from "@/api"
import Badge from "@/components/common/Badge.vue"
import Icon from "@/components/common/Icon.vue"
import { useSettingsStore } from "@/stores/settings"
import { NOTIFICATION_TRIGGER_LABELS } from "@/types/notifications"
import { getApiErrorMessage } from "@/utils"
import { formatDate } from "@/utils/format"
import CustomerTabEmpty from "../CustomerTabEmpty.vue"

const { customerCode } = defineProps<{
	customerCode: string
}>()

const RefreshIcon = "carbon:renew"

const message = useMessage()
const loading = ref(false)
const entries = ref<DispatchLogEntry[]>([])

const dFormats = useSettingsStore().dateFormat

// An alert is its number alone. A Talon card is logged under its alert's number.
const ENTITY_LABELS: Record<NotificationEntityType, string> = {
	alert: "",
	case: "Case",
	case_task: "Task",
	ops_finding: "Talon finding",
	automation_policy: "Talon automation",
	talon_card: "Talon card, alert",
	wazuh_rules_release: "Wazuh rules release",
	attack_surface_scan: "External scan"
}

function entityLabel({ entity_type, entity_id }: DispatchLogEntry): string {
	return `${ENTITY_LABELS[entity_type] ?? entity_type} #${entity_id}`.trim()
}

function triggerLabel(trigger: string): string {
	// What routes saved before the severity filter had a field of its own fired on.
	if (trigger === "severity_critical_or_high") return "Critical / High only"
	return NOTIFICATION_TRIGGER_LABELS[trigger as NotificationTrigger] ?? trigger
}

function statusColor(status: string): "success" | "warning" | "danger" | undefined {
	if (status === "sent") return "success"
	if (status === "skipped") return "warning"
	if (status === "failed") return "danger"
	return undefined
}

const columns = computed<DataTableColumns<DispatchLogEntry>>(() => [
	{
		title: "When",
		key: "dispatched_at",
		width: 160,
		render: row => String(formatDate(row.dispatched_at, dFormats.datetime))
	},
	{
		// Manual and test sends consume the same quota and reach the same
		// customers as automatic ones, so "who hand-sent data where" has to be
		// answerable from this table rather than inferred from the trigger.
		title: "Source",
		key: "trigger_source",
		width: 120,
		render: row =>
			row.trigger_source === "automatic"
				? "automatic"
				: `${row.trigger_source}${row.triggered_by ? ` · ${row.triggered_by}` : ""}`
	},
	{
		// Entity rather than Alert: the log now records case and case-task
		// events too, which carry no alert_id.
		title: "Entity",
		key: "entity_id",
		width: 150,
		render: entityLabel
	},
	{
		title: "Trigger",
		key: "trigger",
		width: 210,
		render: row => triggerLabel(row.trigger)
	},
	{
		title: "Status",
		key: "status",
		width: 146,
		render: row =>
			h(
				Badge,
				{ type: "splitted", color: statusColor(row.status), class: "whitespace-nowrap" },
				{
					label: () => "Status",
					value: () => row.status
				}
			)
	},
	{
		title: "Latency",
		key: "latency_ms",
		width: 100,
		render: row => (row.latency_ms == null ? "—" : `${row.latency_ms} ms`)
	},
	{
		title: "Error / Preview",
		key: "detail",
		maxWidth: 200,
		ellipsis: { tooltip: { to: "body", contentClass: "max-w-[70vw] text-sm!" } },
		render: row => row.error_message || row.payload_preview || ""
	}
])

function refreshList() {
	loading.value = true
	Api.notifications
		.listDispatchLog(customerCode)
		.then(res => {
			if (res.data.success) {
				entries.value = res.data.entries
			} else {
				message.warning(res.data.message || "Failed to load dispatch log")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err) || "Failed to load dispatch log")
		})
		.finally(() => {
			loading.value = false
		})
}

onBeforeMount(refreshList)
</script>
