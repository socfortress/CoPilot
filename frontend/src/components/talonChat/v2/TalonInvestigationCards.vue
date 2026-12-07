<template>
	<section
		class="flex flex-col gap-2"
		aria-label="Proposals from this alert's investigation"
		data-testid="talon-investigation-cards"
	>
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
			<span class="text-sm font-semibold">Proposals from this alert's investigation</span>
			<span class="text-secondary grow text-xs">
				Collections and files the AI Analyst's automatic investigation proposed instead of collecting them.
				Approving one runs it now, as you.
			</span>
			<n-button
				size="tiny"
				secondary
				:loading
				data-testid="talon-investigation-cards-refresh"
				@click="load()"
			>
				Refresh
			</n-button>
		</div>

		<n-alert
			v-if="error"
			type="error"
			:bordered="false"
			class="text-sm"
			data-testid="talon-investigation-cards-error"
		>
			{{ error }}
		</n-alert>

		<div v-if="loading && !ids.length" class="flex items-center justify-center py-4">
			<n-spin size="small" />
		</div>
		<p
			v-else-if="loaded && !ids.length && !error"
			class="text-secondary text-sm"
			data-testid="talon-investigation-cards-empty"
		>
			None for you to decide. An admin, or a responder assigned to the customer, decides an investigation's
			proposals.
		</p>

		<TalonApprovalCard v-for="id of ids" :key="id" :approval-id="id" alert-page />
	</section>
</template>

<script setup lang="ts">
// An alert's investigation cards (talon-analyst AP-5, AP-6b; SPEC D106, D107, D85 e): the collections
// and single files its automatic investigation proposed instead of collecting them, from CoPilot's
// `GET /api/talon/actions?scope=alert&alert_id=N` (the cards the caller may decide, whatever their
// state, newest first). Each is an approval card (`TalonApprovalCard`, which reads its record from
// talon-analyst again and decides it; the page's poll keeps it fresh). Only cards of this alert
// are shown: a row CoPilot's list answers for another alert, or without a job, isn't.
import type { TalonAction } from "@/types/talonActions"
import axios from "axios"
import { NAlert, NButton, NSpin } from "naive-ui"
import { onBeforeUnmount, ref, watch } from "vue"
import Api from "@/api"
import { refusalDetail } from "@/api/endpoints/talonV2"
import { TALON_V2_FAILED } from "@/api/talonV2Parser"
import { isInvestigationCard } from "./approvals"
import TalonApprovalCard from "./TalonApprovalCard.vue"

const { alertId } = defineProps<{ alertId: number }>()

const ids = ref<string[]>([])
const loading = ref(false)
const loaded = ref(false)
const error = ref<string | null>(null)
let controller: AbortController | null = null

function cardsOf(rows: unknown, alert: number): string[] {
	if (!Array.isArray(rows)) return []
	const out: string[] = []
	for (const row of rows as TalonAction[]) {
		if (!row || typeof row.id !== "string" || out.includes(row.id)) continue
		if (isInvestigationCard(row) && row.alert_id === alert) out.push(row.id)
	}
	return out
}

async function load() {
	controller?.abort()
	const own = new AbortController()
	controller = own
	const asked = alertId
	loading.value = true
	try {
		const res = await Api.talonActions.listForAlert(asked, own.signal)
		if (own.signal.aborted) return
		ids.value = cardsOf(res.data?.actions, asked)
		error.value = null
		loaded.value = true
	} catch (err) {
		if (own.signal.aborted || axios.isCancel(err)) return
		error.value = axios.isAxiosError(err) ? refusalDetail(err.response?.data) : TALON_V2_FAILED
		loaded.value = true
	} finally {
		if (controller === own) {
			controller = null
			loading.value = false
		}
	}
}

watch(
	() => alertId,
	() => {
		ids.value = []
		loaded.value = false
		load()
	},
	{ immediate: true }
)

onBeforeUnmount(() => controller?.abort())

defineExpose({ load })
</script>
