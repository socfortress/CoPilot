<template>
	<n-drawer
		:show="scanId !== null"
		:width="WIDTH"
		placement="right"
		:auto-focus="false"
		@update:show="(open: boolean) => !open && emit('close')"
	>
		<n-drawer-content closable :native-scrollbar="false" :body-content-style="{ padding: '16px 20px' }">
			<template #header>
				<div class="flex min-w-0 flex-col gap-1" data-testid="attack-surface-scan-drawer">
					<span class="text-default text-base">{{ scan ? (STAGE_LABELS[scan.stage] ?? scan.stage) : "" }}</span>
					<span v-if="scan" class="flex flex-wrap items-center gap-1.5">
						<n-tag :type="SCAN_STATUS_TAGS[scan.status]" size="tiny" round :bordered="false">
							{{ scan.stopping ? "Stopping" : SCAN_STATUS_LABELS[scan.status] }}
						</n-tag>
						<n-tag size="tiny" round :bordered="false">{{ PROFILE_LABELS[scan.profile] }}</n-tag>
						<n-tag size="tiny" round :bordered="false">{{ TRIGGER_LABELS[scan.trigger_type] }}</n-tag>
					</span>
				</div>
			</template>

			<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>
			<n-spin v-else :show="loading && !scan" class="min-h-40">
				<div v-if="scan" class="flex flex-col gap-5">
					<div class="flex flex-wrap items-center gap-2">
						<n-popconfirm
							v-if="isActiveScan(scan.status) && !scan.stopping"
							positive-text="Cancel the scan"
							negative-text="Keep it"
							@positive-click="cancel()"
						>
							<template #trigger>
								<n-button size="small" secondary :loading="cancelling" data-testid="attack-surface-scan-cancel">Cancel</n-button>
							</template>
							Stop this job, and what would have followed it in this run?
						</n-popconfirm>
						<n-button
							v-if="scan.recheck_asset_id !== null"
							size="small"
							secondary
							data-testid="attack-surface-scan-asset"
							@click="emit('open-asset', scan.recheck_asset_id)"
						>
							Open the asset it re-checked
						</n-button>
						<span class="text-tertiary text-xs">{{ requestedText }}</span>
					</div>

					<n-alert v-if="scan.error" type="error" :bordered="false" data-testid="attack-surface-scan-error">
						{{ scan.error }}
					</n-alert>

					<section class="flex flex-col gap-2">
						<span :class="SECTION_LABEL">What it brought</span>
						<span class="text-default text-sm" data-testid="attack-surface-scan-changes">{{ broughtText }}</span>
						<span v-if="baseline" class="text-tertiary text-xs">
							Its first looks recorded {{ baseline }} {{ baseline === 1 ? "thing" : "things" }} as they were found.
						</span>
					</section>

					<section v-if="scan.warnings.length" class="flex flex-col gap-2" data-testid="attack-surface-scan-warnings">
						<span :class="SECTION_LABEL">Warnings</span>
						<n-alert v-for="warning of scan.warnings" :key="warning.code" type="warning" :bordered="false" class="text-xs">
							{{ warning.text ?? warning.code }}
							<span v-if="warning.count > 1" class="text-tertiary">({{ warning.count }})</span>
						</n-alert>
					</section>

					<AttackSurfaceFacts :facts />

					<section v-if="names.length" class="flex flex-col gap-2">
						<span :class="SECTION_LABEL">Names it found</span>
						<p class="text-default m-0 font-mono text-xs break-all"><AttackSurfaceSegments :segments="nameSegments" /></p>
					</section>

					<n-collapse>
						<n-collapse-item title="What copilot-easm was sent" name="request">
							<pre class="bg-secondary/40 text-default m-0 max-h-96 overflow-auto rounded-md p-2 font-mono text-xs break-all whitespace-pre-wrap"><AttackSurfaceText :text="json(scan.request)" /></pre>
						</n-collapse-item>
						<n-collapse-item title="What it reported" name="summary">
							<pre class="bg-secondary/40 text-default m-0 max-h-96 overflow-auto rounded-md p-2 font-mono text-xs break-all whitespace-pre-wrap"><AttackSurfaceText :text="json(scan.summary)" /></pre>
						</n-collapse-item>
					</n-collapse>
				</div>
			</n-spin>
		</n-drawer-content>
	</n-drawer>
</template>

<script setup lang="ts">
import type { AttackSurfaceScanDetail } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NCollapse, NCollapseItem, NDrawer, NDrawerContent, NPopconfirm, NSpin, NTag, useMessage } from "naive-ui"
import { computed, onBeforeUnmount, ref, watch } from "vue"
import Api from "@/api"
import { SECTION_LABEL } from "@/components/common/section-label"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import {
	baselineCount,
	changesText,
	isActiveScan,
	PROFILE_LABELS,
	progressText,
	SCAN_STATUS_LABELS,
	SCAN_STATUS_TAGS,
	STAGE_LABELS,
	TRIGGER_LABELS
} from "./attackSurface"
import AttackSurfaceFacts from "./AttackSurfaceFacts.vue"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText } from "./format"
import { listSegments, namesFound, scanFacts } from "./serviceFacts"

const { customerCode, scanId } = defineProps<{ customerCode: string; scanId: number | null }>()
const emit = defineEmits<{
	(e: "close"): void
	(e: "open-asset", assetId: number): void
	(e: "changed"): void
}>()

const WIDTH = "min(680px, 100vw)"
/** How often a job under way is read again while its drawer is open. */
const POLL_MS = 10_000

const message = useMessage()
const dFormats = useSettingsStore().dateFormat

const loading = ref(false)
const error = ref<string | null>(null)
const scan = ref<AttackSurfaceScanDetail | null>(null)
const cancelling = ref(false)
let timer: ReturnType<typeof setTimeout> | null = null

const facts = computed(() => (scan.value ? scanFacts(scan.value) : []))
const names = computed(() => (scan.value ? namesFound(scan.value) : []))
const nameSegments = computed(() => listSegments(names.value))
const baseline = computed(() => baselineCount(scan.value?.changes))

const requestedText = computed(() => {
	const current = scan.value
	if (!current) return ""
	const parts = [`Queued ${dateText(current.queued_at, dFormats.datetime)}`]
	if (current.requested_by_username) parts[0] += ` by ${current.requested_by_username}`
	if (current.started_at && current.finished_at) {
		parts.push(`took ${dayjs.duration(dayjs(current.finished_at).diff(current.started_at)).humanize()}`)
	} else if (current.started_at) {
		parts.push(`started ${dayjs(current.started_at).fromNow()}`)
	}
	return parts.join(", ")
})

const broughtText = computed(() => {
	const current = scan.value
	if (!current) return ""
	if (isActiveScan(current.status)) return progressText(current) || "Under way: nothing stored yet."
	return changesText(current.changes) || "Nothing new: what it saw was as before."
})

function json(value: unknown): string {
	return JSON.stringify(value ?? {}, null, 2)
}

function stopPolling() {
	if (timer) clearTimeout(timer)
	timer = null
}

/** A job under way is read again while it stays open, and the lists behind once it ends. */
function poll() {
	stopPolling()
	if (!scan.value || !isActiveScan(scan.value.status)) return
	timer = setTimeout(async () => {
		if (document.visibilityState === "visible") {
			const before = scan.value?.status
			await load(true)
			if (before && !isActiveScan(scan.value?.status)) emit("changed")
		}
		poll()
	}, POLL_MS)
}

async function load(quiet = false) {
	if (scanId === null) return
	const wanted = scanId
	if (!quiet) loading.value = true
	try {
		const res = await Api.attackSurface.getScan(customerCode, wanted)
		if (wanted !== scanId) return
		scan.value = res.data.scan
		error.value = null
	} catch (err) {
		if (wanted === scanId && !quiet) error.value = getApiErrorMessage(err as ApiError) || "The scan couldn't be read."
	} finally {
		loading.value = false
	}
}

async function cancel() {
	if (!scan.value) return
	cancelling.value = true
	try {
		const res = await Api.attackSurface.cancelScan(customerCode, scan.value.id)
		scan.value = res.data.scan
		message.success(res.data.message)
		emit("changed")
		poll()
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The scan couldn't be cancelled.")
	} finally {
		cancelling.value = false
	}
}

watch(
	() => scanId,
	async id => {
		stopPolling()
		scan.value = null
		error.value = null
		if (id === null) return
		await load()
		poll()
	},
	{ immediate: true }
)

onBeforeUnmount(stopPolling)
</script>
