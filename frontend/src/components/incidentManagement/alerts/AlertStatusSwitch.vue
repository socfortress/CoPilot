<template>
	<n-popselect
		v-model:value="statusSelected"
		v-model:show="listVisible"
		:options="statusOptions"
		:render-label="renderStatusLabel"
		:disabled="loading"
		size="medium"
		scrollable
		to="body"
	>
		<slot :loading :open="listVisible" />
	</n-popselect>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import type { Alert, AlertStatus } from "@/types/incidentManagement/alerts"
import { NPopselect, useMessage } from "naive-ui"
import { computed, onBeforeMount, ref, toRefs, watch } from "vue"
import Api from "@/api"
import { renderStatusLabel } from "@/components/incidentManagement/common/renderStatusLabel"
import { STATUS_OPTIONS } from "@/components/incidentManagement/common/status"
import { getApiErrorMessage } from "@/utils"

const props = defineProps<{
	alert: Alert
}>()
const emit = defineEmits<{
	(e: "updated", value: Alert): void
}>()

const { alert } = toRefs(props)

const loading = ref(false)
const message = useMessage()
const listVisible = ref(false)
const status = computed(() => alert.value.status)
const statusOptions = [...STATUS_OPTIONS]
const statusSelected = ref<AlertStatus | null>(null)

function updateStatus() {
	if (statusSelected.value && statusSelected.value !== status.value) {
		loading.value = true

		Api.incidentManagement.alerts
			.updateAlertStatus(alert.value.id, statusSelected.value)
			.then(res => {
				if (res.data.success && statusSelected.value) {
					emit("updated", { ...alert.value, status: statusSelected.value })
				} else {
					message.warning(res.data?.message || "An error occurred. Please try again later.")
				}
			})
			.catch(err => {
				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
			})
			.finally(() => {
				loading.value = false
			})
	}
}

watch(statusSelected, () => {
	updateStatus()
})

onBeforeMount(() => {
	if (status.value) {
		statusSelected.value = status.value
	}
})
</script>
