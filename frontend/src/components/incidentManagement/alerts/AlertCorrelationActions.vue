<template>
	<div class="corr-actions">
		<span class="corr-actions-label">Incident</span>

		<n-button size="small" secondary :loading="creating" @click="createCase()">
			<template #icon><Icon name="carbon:folder-add" :size="15" /></template>
			Create case<span v-if="count > 1" class="corr-actions-n">{{ count }}</span>
		</n-button>

		<n-button size="small" secondary :loading="acking" @click="acknowledge()">
			<template #icon><Icon name="carbon:in-progress" :size="15" /></template>
			Acknowledge<span v-if="count > 1" class="corr-actions-n">{{ count }}</span>
		</n-button>

		<n-button size="small" secondary :loading="investigating" @click="investigate()">
			<template #icon><Icon name="carbon:machine-learning-model" :size="15" /></template>
			Investigate with AI Analyst
		</n-button>
	</div>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import { NButton, useDialog, useMessage } from "naive-ui"
import { computed, ref } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useNavigation } from "@/composables/useNavigation"
import { useAuthStore } from "@/stores/auth"
import { getApiErrorMessage } from "@/utils"

// Actions that operate on the WHOLE correlated incident — every CoPilot alert fused into it — rather
// than the single alert being viewed. For a one-alert incident they act on that alert; the point is
// the multi-alert case, where an analyst can case/acknowledge the cluster in one step.
const props = defineProps<{
	// Every distinct CoPilot alert in the incident.
	alertIds: number[]
	customerCode: string
	// The alert the tab was opened from — always one of alertIds; the case is seeded from it.
	primaryAlertId: number
}>()
const emit = defineEmits<{
	// A status/assignee change landed, so the parent should refetch the alert it shows.
	(e: "updated"): void
}>()

const message = useMessage()
const dialog = useDialog()
const authStore = useAuthStore()
const { routeIncidentManagementCases } = useNavigation()

const count = computed(() => props.alertIds.length)
const creating = ref(false)
const acking = ref(false)
const investigating = ref(false)

const plural = (n: number) => (n === 1 ? "alert" : "alerts")

// --- Create one case from the incident, linking every alert in it -----------------------------
function createCase() {
	dialog.info({
		title: "Create case from this incident",
		content:
			count.value > 1
				? `Create a new case and link all ${count.value} alerts in this incident to it?`
				: "Create a new case from this alert?",
		positiveText: "Create case",
		negativeText: "Cancel",
		onPositiveClick: () => doCreateCase()
	})
}
async function doCreateCase() {
	creating.value = true
	try {
		// Seed the case from the viewed alert (the backend prefills from it), then bulk-link the rest.
		const res = await Api.incidentManagement.cases.createCaseFromAlert(props.primaryAlertId)
		const caseId = res.data?.case_alert_link?.case_id
		if (!res.data?.success || !caseId) {
			message.warning(res.data?.message || "Couldn't create the case")
			return
		}
		const rest = props.alertIds.filter(id => id !== props.primaryAlertId)
		if (rest.length) {
			try {
				await Api.incidentManagement.cases.multiLinkCase(rest, caseId)
			} catch {
				message.warning(`Case #${caseId} created, but some alerts couldn't be linked`)
			}
		}
		message.success(`Case #${caseId} created from ${count.value} ${plural(count.value)}`)
		emit("updated")
		// navigate(), not router.push(): the helper returns an EntityRoute, which router.push reads
		// as the current page, so the analyst stayed on the alert instead of opening the new case.
		routeIncidentManagementCases(caseId).navigate()
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't create the case")
	} finally {
		creating.value = false
	}
}

// --- Acknowledge: take the whole incident (In progress + assign to me) ------------------------
function acknowledge() {
	const me = authStore.userName
	dialog.info({
		title: "Acknowledge incident",
		content: `Set ${count.value} ${plural(count.value)} to In progress${me ? ` and assign ${count.value > 1 ? "them" : "it"} to you (${me})` : ""}?`,
		positiveText: "Acknowledge",
		negativeText: "Cancel",
		onPositiveClick: () => doAcknowledge()
	})
}
async function doAcknowledge() {
	acking.value = true
	try {
		const me = authStore.userName
		const statusRes = await Api.incidentManagement.alerts.bulkUpdateAlertStatus(props.alertIds, "IN_PROGRESS")
		if (me) {
			try {
				await Api.incidentManagement.alerts.bulkUpdateAlertAssignedUser(props.alertIds, me)
			} catch {
				// non-fatal: the status change is the acknowledgement; assignment is a bonus
			}
		}
		const notUpdated = statusRes.data?.not_updated_alert_ids?.length ?? 0
		if (notUpdated > 0) {
			message.warning(`Acknowledged ${count.value - notUpdated} of ${count.value} ${plural(count.value)} (${notUpdated} couldn't be updated)`)
		} else {
			message.success(`Incident acknowledged — ${count.value} ${plural(count.value)} set to In progress`)
		}
		emit("updated")
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't acknowledge the incident")
	} finally {
		acking.value = false
	}
}

// --- Investigate with the AI Analyst (Talon) --------------------------------------------------
function investigate() {
	investigating.value = true
	Api.talon
		.investigate({ alert_id: props.primaryAlertId, customer_code: props.customerCode, sender: "copilot" })
		.then(res => {
			if (res.data.success) message.success(res.data.message || "Investigation triggered")
			else message.warning(res.data.message || "Failed to trigger investigation")
		})
		.catch(err => message.error(getApiErrorMessage(err as ApiError) || "Failed to trigger investigation"))
		.finally(() => {
			investigating.value = false
		})
}
</script>

<style scoped lang="scss">
.corr-actions {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
	margin-top: 11px;
	padding-top: 11px;
	border-top: 1px solid var(--border-color);

	.corr-actions-label {
		font-size: 10px;
		font-weight: 600;
		text-transform: uppercase;
		letter-spacing: 0.04em;
		color: var(--text-color-tertiary, var(--text-color-secondary));
		margin-right: 2px;
	}
	.corr-actions-n {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-width: 16px;
		height: 16px;
		padding: 0 4px;
		margin-left: 6px;
		border-radius: 999px;
		font-size: 10px;
		font-weight: 700;
		background: color-mix(in srgb, var(--primary-color) 16%, transparent);
		color: var(--primary-color);
	}
}
</style>
