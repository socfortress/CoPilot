<template>
	<div class="flex flex-col gap-3 pt-2" data-testid="attack-surface-scans">
		<p class="text-secondary m-0 max-w-3xl text-xs">
			A run is the jobs of one window: a discovery of the names, a port scan of what is in scope, a second discovery
			for the names the certificates gave, and a probe of the websites. A customer's first run is a small sample.
		</p>

		<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>

		<div v-if="loading && !runs.length" class="flex flex-col gap-2">
			<n-skeleton v-for="n of 3" :key="n" :height="72" :sharp="false" class="rounded-md" />
		</div>
		<n-empty v-else-if="!runs.length && !error" description="Never scanned" class="py-10" />
		<section
			v-for="run of runs"
			:key="run.run_id"
			class="border-default bg-default overflow-hidden rounded-lg border"
			:data-testid="`attack-surface-run-${run.id}`"
		>
			<header class="bg-secondary border-default flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2">
				<n-tag :type="OUTCOME_TAGS[run.outcome]" size="small" round :bordered="false">
					{{ OUTCOME_LABELS[run.outcome] }}
				</n-tag>
				<span class="text-default text-sm font-medium">{{ PROFILE_LABELS[run.profile] }}</span>
				<span class="text-secondary text-xs">
					<template v-if="run.trigger_type === 'recheck'">Re-check</template>
					<template v-else>{{ TRIGGER_LABELS[run.trigger_type] }}</template>
					<template v-if="run.requested_by_username">
						by
						<AttackSurfaceText :text="run.requested_by_username" />
					</template>
				</span>
				<button
					v-if="run.recheck_asset_id !== null"
					type="button"
					class="text-primary text-xs hover:underline"
					@click="emit('open-asset', run.recheck_asset_id)"
				>
					Open the asset
				</button>
				<span class="text-tertiary ml-auto text-xs" :title="dateText(run.queued_at, dFormats.datetime)">
					{{ dateText(run.queued_at, dFormats.datetime) }}
					<template v-if="run.ended_at">· took {{ took(run.queued_at, run.ended_at) }}</template>
				</span>
			</header>
			<div class="divide-border flex flex-col divide-y">
				<div
					v-for="job of run.jobs"
					:key="job.id"
					class="hover:bg-secondary/40 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 px-4 py-2 sm:grid-cols-[10rem_8rem_minmax(0,1fr)_auto]"
					:data-testid="`attack-surface-job-${job.id}`"
				>
					<button
						type="button"
						class="text-default text-left text-sm hover:underline"
						:data-testid="`attack-surface-job-open-${job.id}`"
						@click="emit('open-scan', job.id)"
					>
						{{ STAGE_LABELS[job.stage] ?? job.stage }}
					</button>
					<span class="justify-self-end sm:justify-self-start">
						<n-tag :type="SCAN_STATUS_TAGS[job.status]" size="tiny" round :bordered="false">
							{{ job.stopping ? "Stopping" : SCAN_STATUS_LABELS[job.status] }}
						</n-tag>
					</span>
					<span class="text-secondary col-span-2 min-w-0 text-xs sm:col-span-1">
						<template v-if="job.error">{{ job.error }}</template>
						<template v-else-if="isActiveScan(job.status)">{{ progressText(job) || "Waiting" }}</template>
						<template v-else>{{ changesText(job.changes) || noChanges(job) }}</template>
						<span v-if="job.warnings.length" class="text-warning ml-1">
							· {{ job.warnings.length }} {{ job.warnings.length === 1 ? "warning" : "warnings" }}
						</span>
					</span>
					<span class="col-span-2 flex justify-end sm:col-span-1">
						<n-popconfirm
							v-if="isActiveScan(job.status) && !job.stopping"
							positive-text="Cancel the scan"
							negative-text="Keep it"
							@positive-click="cancel(job)"
						>
							<template #trigger>
								<n-button size="tiny" secondary :loading="cancelling === job.id" :data-testid="`attack-surface-job-cancel-${job.id}`">
									Cancel
								</n-button>
							</template>
							Stop this job, and what would have followed it in this run?
						</n-popconfirm>
					</span>
				</div>
			</div>
		</section>
		<div v-if="more" class="flex justify-center">
			<n-button size="small" secondary :loading @click="loadMore()">Show older runs</n-button>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { AttackSurfaceRun, AttackSurfaceScan } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NEmpty, NPopconfirm, NSkeleton, NTag, useMessage } from "naive-ui"
import { onBeforeMount, onBeforeUnmount, ref, watch } from "vue"
import Api from "@/api"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import {
	baselineCount,
	changesText,
	isActiveScan,
	OUTCOME_LABELS,
	OUTCOME_TAGS,
	PROFILE_LABELS,
	progressText,
	SCAN_STATUS_LABELS,
	SCAN_STATUS_TAGS,
	STAGE_LABELS,
	TRIGGER_LABELS
} from "./attackSurface"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText } from "./format"
import { useLatest } from "./useLatest"

const { customerCode, reloadKey } = defineProps<{ customerCode: string; reloadKey: number }>()
const emit = defineEmits<{
	(e: "open-scan", scanId: number): void
	(e: "open-asset", assetId: number): void
	(e: "changed"): void
}>()

const PAGE_SIZE = 20
/** The most runs one read may ask for. */
const MAX_PAGE = 200
/** While a run is under way its jobs are read again this often (and only while the page is shown). */
const POLL_MS = 10_000

const message = useMessage()
const dFormats = useSettingsStore().dateFormat
const latest = useLatest()

const loading = ref(false)
const error = ref<string | null>(null)
const runs = ref<AttackSurfaceRun[]>([])
const more = ref(false)
const cancelling = ref<number | null>(null)
let timer: ReturnType<typeof setInterval> | null = null

function took(from: string, to: string): string {
	return dayjs.duration(dayjs(to).diff(dayjs(from))).humanize()
}

function noChanges(job: AttackSurfaceScan): string {
	const first = baselineCount(job.changes)
	if (first) return `First look: ${first} ${first === 1 ? "thing" : "things"} found`
	return job.status === "cancelled" ? "" : "Nothing changed"
}

async function load(append = false, quiet = false) {
	if (!quiet) loading.value = true
	try {
		const before = append ? runs.value.at(-1)?.id : undefined
		// A quiet read refreshes what is shown, as far back as it goes.
		const limit = quiet ? Math.min(Math.max(runs.value.length, PAGE_SIZE), MAX_PAGE) : PAGE_SIZE
		const res = await latest.run(signal => Api.attackSurface.getRuns({ customer_codes: [customerCode], before, limit }, signal))
		if (!res) return
		runs.value = append ? [...runs.value, ...res.data.runs] : res.data.runs
		more.value = res.data.more
		error.value = null
	} catch (err) {
		if (!quiet) error.value = getApiErrorMessage(err as ApiError) || "The scans couldn't be read."
	} finally {
		if (!latest.busy()) loading.value = false
	}
}

function loadMore() {
	void load(true)
}

async function cancel(job: AttackSurfaceScan) {
	cancelling.value = job.id
	try {
		const res = await Api.attackSurface.cancelScan(customerCode, job.id)
		message.success(res.data.message)
		emit("changed")
		await load(false, true)
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The scan couldn't be cancelled.")
	} finally {
		cancelling.value = null
	}
}

watch(
	() => reloadKey,
	() => void load(false, true)
)

onBeforeMount(() => {
	void load()
	timer = setInterval(() => {
		if (document.visibilityState === "visible" && runs.value.some(run => run.outcome === "active")) void load(false, true)
	}, POLL_MS)
})

onBeforeUnmount(() => {
	if (timer) clearInterval(timer)
})
</script>
