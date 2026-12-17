<template>
	<CardKV v-if="failure || shown.length" data-testid="alert-asset-context">
		<template #key>asset context</template>
		<template #value>
			<div v-if="failure" class="flex flex-wrap items-center gap-3 font-sans text-sm">
				<span class="text-secondary">{{ failure }}</span>
				<n-button size="tiny" @click="load(alert.id)">Try again</n-button>
			</div>

			<div v-else class="flex flex-col gap-3 font-sans">
				<!-- -mx-3 cancels CardKV's value padding, so each divider runs from edge to edge. -->
				<div class="divide-border -mx-3 flex flex-col divide-y">
					<AlertAssetContextRow
						v-for="asset of visible"
						:key="asset.asset_id"
						:asset
						:priority-label
						class="px-3 py-3 first:pt-1 last:pb-1"
					/>
				</div>

				<n-button v-if="hidden > 0" text size="tiny" type="primary" class="self-start" @click="expanded = true">
					Show {{ hidden }} more
				</n-button>
			</div>
		</template>
	</CardKV>
</template>

<script setup lang="ts">
// The criticality, role and tags of the agents behind an alert's assets (#1410), so an analyst triaging it
// sees what the host is. The backend matches each asset to an agent of the alert's own customer only.
// Shown once one asset matched an agent: alerts about users or mailboxes have none. The asset whose agent's
// criticality the alert's priority went by is marked, and an asset not matched yet says so (#1412).
import type { Alert } from "@/types/incidentManagement/alerts"
import { NButton } from "naive-ui"
import { computed, shallowRef, watch } from "vue"
import CardKV from "@/components/common/cards/CardKV.vue"
import AlertAssetContextRow from "./AlertAssetContextRow.vue"
import { useAlertAssetContext } from "./useAlertAssetContext"

const { alert } = defineProps<{ alert: Pick<Alert, "id" | "assets" | "priority_change"> }>()

const SHOWN = 5

const { assets, failure, load } = useAlertAssetContext()
const expanded = shallowRef(false)

const shown = computed(() => (assets.value.some(asset => asset.match !== "none") ? assets.value : []))
const visible = computed(() => (expanded.value ? shown.value : shown.value.slice(0, SHOWN)))
const hidden = computed(() => shown.value.length - visible.value.length)
// The highest criticality decides the priority; only Critical and Low move it a step.
const priorityLabel = computed(() => {
	if (alert.priority_change === "raised") return "Raised the priority"
	if (alert.priority_change === "lowered") return "Lowered the priority"
	return "Highest criticality"
})

watch(
	() => [alert.id, alert.assets.length],
	() => {
		expanded.value = false
		load(alert.id)
	},
	{ immediate: true }
)
</script>
