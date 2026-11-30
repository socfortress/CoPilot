<template>
	<section class="flex flex-col gap-3" aria-label="Automated actions and dry runs" data-testid="automation-starts">
		<p
			v-if="alertId !== undefined && alertId !== null"
			class="text-secondary text-sm"
			data-testid="automation-starts-intro"
		>
			What the AI Analyst's automatic investigation of this alert started, or would have started in a dry run.
			Whether each was right is the evidence that earns automation levels 2–4 their auto for this customer, or
			takes it away.
		</p>
		<div v-else class="flex flex-wrap items-end gap-3">
			<label class="flex flex-col gap-1">
				<span class="text-secondary text-xs">Level</span>
				<n-select
					v-model:value="level"
					:options="levelOptions"
					clearable
					placeholder="Every level"
					size="small"
					class="w-36!"
					data-testid="automation-starts-filter-level"
				/>
			</label>
			<label class="flex flex-col gap-1">
				<span class="text-secondary text-xs">Kind</span>
				<n-select
					v-model:value="mode"
					:options="modeOptions"
					clearable
					placeholder="Both"
					size="small"
					class="w-44!"
					data-testid="automation-starts-filter-kind"
				/>
			</label>
			<label class="flex flex-col gap-1">
				<span class="text-secondary text-xs">Decision</span>
				<n-select
					v-model:value="judged"
					:options="judgedOptions"
					clearable
					placeholder="Any"
					size="small"
					class="w-40!"
					data-testid="automation-starts-filter-decision"
				/>
			</label>
			<n-button
				size="small"
				secondary
				class="ml-auto"
				:loading
				data-testid="automation-starts-refresh"
				@click="load()"
			>
				Refresh
			</n-button>
		</div>

		<n-alert v-if="failure" type="error" :bordered="false" size="small" data-testid="automation-starts-error">
			{{ failure.detail }}
		</n-alert>
		<p v-if="loaded && !canJudge" class="text-secondary text-xs" data-testid="automation-starts-read-only">
			Only an admin, or a responder assigned to this customer, can decide on these.
		</p>

		<n-spin :show="loading && !rows.length">
			<div v-if="rows.length" class="flex flex-col gap-2">
				<TalonAutomationStartRow
					v-for="row of rows"
					:key="row.id"
					:start="row"
					:can-judge
					:show-alert="alertId === undefined || alertId === null"
					@judged="onJudged"
				/>
			</div>
			<p
				v-else-if="loaded && !failure"
				class="text-secondary py-4 text-center text-sm"
				data-testid="automation-starts-empty"
			>
				{{ emptyText }}
			</p>
			<div v-else class="min-h-16" />
		</n-spin>

		<div v-if="nextBeforeId !== null" class="flex justify-center">
			<n-button
				size="small"
				secondary
				:loading="loadingMore"
				data-testid="automation-starts-more"
				@click="loadMore()"
			>
				Load more
			</n-button>
		</div>
	</section>
</template>

<script setup lang="ts">
// The automated starts and dry runs to decide on (talon-analyst plan AP-2b, SPEC D104;
// `GET /api/talon/v2/automation/{customer_code}/starts`): a customer's, filtered by level, kind and
// decision, or one alert's (`alertId`). People's decisions here are the evidence that earns levels
// 2–4 their auto. Who may decide is CoPilot's `can_judge`: an admin, or a responder assigned to the
// customer; anyone else who may open it reads.
import type {
	TalonAutomationJudgmentResult,
	TalonAutomationLevelGate,
	TalonAutomationStart,
	TalonAutomationStartsQuery
} from "@/api/endpoints/talonAutomation"
import type { TalonFailure } from "@/api/endpoints/talonUsage"
import { NAlert, NButton, NSelect, NSpin } from "naive-ui"
import { computed, onBeforeUnmount, ref, watch } from "vue"
import Api from "@/api"
import { AUTOMATION_LEVELS } from "@/api/endpoints/talonAutomation"
import { talonFailure } from "@/api/endpoints/talonUsage"
import TalonAutomationStartRow from "./TalonAutomationStartRow.vue"

const props = withDefaults(
	defineProps<{
		customerCode: string
		/** Only this alert's rows, without filters. */
		alertId?: number | null
		pageSize?: number
	}>(),
	{ alertId: null, pageSize: 25 }
)

const emit = defineEmits<{
	/** A decision changed a level 2–4's gate: its state after the decision. */
	(e: "gate", gate: TalonAutomationLevelGate): void
}>()

const levelOptions = AUTOMATION_LEVELS.map(value => ({ label: `Level ${value}`, value }))
const modeOptions = [
	{ label: "Automated starts", value: "auto" },
	{ label: "Dry runs", value: "shadow" }
]
const judgedOptions = [
	{ label: "Not decided", value: "no" },
	{ label: "Decided", value: "yes" }
]

const level = ref<number | null>(null)
const mode = ref<"auto" | "shadow" | null>(null)
const judged = ref<"yes" | "no" | null>(null)

const rows = ref<TalonAutomationStart[]>([])
const canJudge = ref(false)
const nextBeforeId = ref<number | null>(null)
const loading = ref(false)
const loadingMore = ref(false)
const loaded = ref(false)
const failure = ref<TalonFailure | null>(null)

const filtered = computed(() => level.value !== null || mode.value !== null || judged.value !== null)
const emptyText = computed(() => {
	if (props.alertId !== null && props.alertId !== undefined) return "No automated actions or dry runs for this alert."
	return filtered.value ? "Nothing matches these filters." : "No automated actions or dry runs for this customer yet."
})

function query(beforeId: number | null): TalonAutomationStartsQuery {
	if (props.alertId !== null && props.alertId !== undefined) {
		return { alert_id: props.alertId, limit: props.pageSize, before_id: beforeId }
	}
	return {
		level: level.value,
		mode: mode.value,
		judged: judged.value === null ? null : judged.value === "yes",
		limit: props.pageSize,
		before_id: beforeId
	}
}

let controller: AbortController | null = null

async function load() {
	controller?.abort()
	controller = new AbortController()
	const signal = controller.signal
	loading.value = true
	loadingMore.value = false
	failure.value = null
	try {
		const res = await Api.talonAutomation.listStarts(props.customerCode, query(null), signal)
		rows.value = res.data.starts
		canJudge.value = res.data.can_judge
		nextBeforeId.value = res.data.next_before_id
		loaded.value = true
	} catch (err) {
		if (signal.aborted) return
		failure.value = talonFailure(err)
		rows.value = []
		nextBeforeId.value = null
		loaded.value = true
	} finally {
		if (!signal.aborted) loading.value = false
	}
}

async function loadMore() {
	if (nextBeforeId.value === null || loadingMore.value || loading.value) return
	const signal = controller?.signal
	loadingMore.value = true
	try {
		const res = await Api.talonAutomation.listStarts(props.customerCode, query(nextBeforeId.value), signal)
		if (signal?.aborted) return
		const seen = new Set(rows.value.map(row => row.id))
		rows.value = [...rows.value, ...res.data.starts.filter(row => !seen.has(row.id))]
		nextBeforeId.value = res.data.next_before_id
	} catch (err) {
		if (signal?.aborted) return
		failure.value = talonFailure(err)
	} finally {
		loadingMore.value = false
	}
}

function onJudged(result: TalonAutomationJudgmentResult) {
	const index = rows.value.findIndex(row => row.id === result.start.id)
	if (index >= 0) rows.value.splice(index, 1, result.start)
	if (result.level_gate) emit("gate", result.level_gate)
}

watch(
	() => [props.customerCode, props.alertId, level.value, mode.value, judged.value],
	() => load(),
	{ immediate: true }
)
onBeforeUnmount(() => controller?.abort())

defineExpose({ load })
</script>
