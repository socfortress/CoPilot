<template>
	<section class="border-default bg-default flex flex-col overflow-hidden rounded-lg border" data-testid="attack-surface-settings">
		<!-- Whether this customer is scanned. -->
		<header class="bg-secondary border-default flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-3">
			<div class="flex min-w-0 flex-col gap-0.5">
				<span class="text-default font-semibold">Scanning</span>
				<span class="text-secondary text-xs">{{ settings.enabled ? "This customer is scanned in the windows below." : "This customer isn't scanned." }}</span>
			</div>
			<n-tag :type="state.type" size="small" round :bordered="false" class="ml-auto" data-testid="attack-surface-settings-state">
				<template #icon><Icon :name="state.icon" :size="14" /></template>
				{{ state.label }}
			</n-tag>
			<template v-if="canEdit">
				<n-button
					v-if="!settings.enabled"
					type="primary"
					size="small"
					:disabled="saving"
					data-testid="attack-surface-switch-on"
					@click="openApproval()"
				>
					Switch on…
				</n-button>
				<n-popconfirm v-else positive-text="Switch off" negative-text="Keep scanning" @positive-click="save(false)">
					<template #trigger>
						<n-button size="small" secondary :loading="saving" data-testid="attack-surface-switch-off">Switch off…</n-button>
					</template>
					<div class="max-w-72">
						No new scan of this customer starts, and one under way stops within a minute. Switching on again
						needs the end customer's approval confirmed again.
					</div>
				</n-popconfirm>
			</template>
		</header>

		<div class="flex flex-col gap-5 px-4 py-4">
			<n-alert v-for="block of blocks" :key="block" type="warning" :bordered="false" class="text-xs">
				{{ BLOCK_TEXT[block] }}
			</n-alert>
			<span v-if="acknowledged.length" class="text-secondary text-xs" data-testid="attack-surface-acknowledged">
				<AttackSurfaceSegments :segments="acknowledged" />
			</span>

			<!-- When it is scanned. -->
			<div class="flex flex-col gap-3">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<span :class="SECTION_LABEL">When</span>
					<n-select
						v-model:value="draft.timezone"
						:options="zones"
						filterable
						size="small"
						class="w-64!"
						:disabled="!canEdit"
						aria-label="Time zone"
						data-testid="attack-surface-timezone"
					/>
				</div>

				<div class="border-default divide-border flex flex-col divide-y rounded-lg border">
					<div class="flex flex-col gap-2 px-3 py-3 sm:flex-row sm:items-center">
						<n-switch v-model:value="draft.daily_enabled" :disabled="!canEdit" aria-label="Daily scan" data-testid="attack-surface-daily" />
						<div class="flex min-w-0 flex-1 flex-col gap-0.5">
							<span class="text-default text-sm font-medium">Daily</span>
							<span class="text-tertiary text-xs">The ports that matter most, on everything in scope.</span>
						</div>
						<div class="flex flex-wrap items-center gap-2 text-sm">
							<span class="text-secondary">from</span>
							<n-select
								v-model:value="draft.dailyStart"
								:options="HOUR_OPTIONS"
								size="small"
								class="w-24!"
								:disabled="!canEdit"
								aria-label="Daily window starts"
							/>
							<span class="text-secondary">for</span>
							<n-input-number
								v-model:value="draft.dailyHours"
								:min="1"
								:max="DAILY_HOURS_MAX"
								:precision="0"
								size="small"
								class="w-24!"
								:disabled="!canEdit"
								aria-label="Daily window hours"
							/>
							<span class="text-secondary">hours</span>
						</div>
					</div>
					<div class="flex flex-col gap-2 px-3 py-3 sm:flex-row sm:items-center">
						<n-switch v-model:value="draft.weekly_enabled" :disabled="!canEdit" aria-label="Weekly scan" data-testid="attack-surface-weekly" />
						<div class="flex min-w-0 flex-1 flex-col gap-0.5">
							<span class="text-default text-sm font-medium">Weekly</span>
							<span class="text-tertiary text-xs">Every TCP port. It takes hours.</span>
						</div>
						<div class="flex flex-wrap items-center gap-2 text-sm">
							<n-select
								v-model:value="draft.weeklyDay"
								:options="DAY_OPTIONS"
								size="small"
								class="w-32!"
								:disabled="!canEdit"
								aria-label="Weekly window day"
							/>
							<span class="text-secondary">from</span>
							<n-select
								v-model:value="draft.weeklyStart"
								:options="HOUR_OPTIONS"
								size="small"
								class="w-24!"
								:disabled="!canEdit"
								aria-label="Weekly window starts"
							/>
							<span class="text-secondary">for</span>
							<n-input-number
								v-model:value="draft.weeklyHours"
								:min="1"
								:max="WEEKLY_HOURS_MAX"
								:precision="0"
								size="small"
								class="w-24!"
								:disabled="!canEdit"
								aria-label="Weekly window hours"
							/>
							<span class="text-secondary">hours</span>
						</div>
					</div>
					<div class="flex flex-col gap-2 px-3 py-3 sm:flex-row sm:items-center">
						<n-switch v-model:value="draft.udp_enabled" :disabled="!canEdit" aria-label="UDP scan" data-testid="attack-surface-udp" />
						<div class="flex min-w-0 flex-1 flex-col gap-0.5">
							<span class="text-default text-sm font-medium">UDP</span>
							<span class="text-tertiary text-xs">The UDP ports that matter most, in the weekly window.</span>
						</div>
					</div>
				</div>
				<n-alert v-if="nothingScheduled(draft)" type="warning" :bordered="false" class="text-xs">
					No scan is switched on: nothing would be scanned, even with scanning on.
				</n-alert>
				<span class="text-tertiary text-xs">
					Times are in the time zone above. A scan that hasn't finished when its window ends stops, and goes on in the next one.
				</span>
			</div>

			<!-- How it is scanned. -->
			<div class="flex flex-col gap-3">
				<span :class="SECTION_LABEL">Options</span>
				<div class="grid gap-4 sm:grid-cols-2">
					<label class="flex flex-col gap-1">
						<span class="text-default text-sm">Extra ports</span>
						<n-input
							v-model:value="draft.extraPorts"
							size="small"
							placeholder="8443, 9000"
							:status="portsProblem ? 'error' : undefined"
							:disabled="!canEdit"
							data-testid="attack-surface-extra-ports"
						/>
						<span class="text-tertiary text-xs">Added to the daily scan's list, for services the customer runs on ports of its own.</span>
					</label>
					<label class="flex flex-col gap-1">
						<span class="text-default text-sm">Rate</span>
						<n-input-number
							v-model:value="draft.maxRate"
							:min="1"
							:max="MAX_RATE"
							:precision="0"
							clearable
							size="small"
							placeholder="The runner's share"
							:disabled="!canEdit"
							data-testid="attack-surface-max-rate"
						>
							<template #suffix>packets a second</template>
						</n-input-number>
						<span class="text-tertiary text-xs">At most this fast. Empty: this customer's share of the runner's budget.</span>
					</label>
				</div>
				<div class="flex items-start gap-3">
					<n-switch
						v-model:value="draft.ssl_enum_ciphers"
						:disabled="!canEdit"
						aria-label="List each TLS server's ciphers"
						data-testid="attack-surface-ciphers"
					/>
					<div class="flex flex-col gap-0.5">
						<span class="text-default text-sm">List each TLS server's ciphers</span>
						<span class="text-tertiary text-xs">
							Finds servers that still offer TLS 1.0 or 1.1. Slower: a connection for each cipher it tries.
						</span>
					</div>
				</div>
			</div>

			<div v-if="canEdit" class="border-default flex flex-wrap items-center gap-2 border-t pt-4">
				<n-button type="primary" size="small" :disabled="!changed || !!problem" :loading="saving" data-testid="attack-surface-settings-save" @click="save(settings.enabled)">
					Save
				</n-button>
				<n-button size="small" secondary :disabled="!changed || saving" @click="reset()">Undo changes</n-button>
				<span v-if="problem && changed" class="text-error text-xs" data-testid="attack-surface-settings-problem">{{ problem }}</span>
				<span v-else-if="savedText.length" class="text-tertiary ml-auto text-xs" data-testid="attack-surface-settings-saved">
					<AttackSurfaceSegments :segments="savedText" />
				</span>
			</div>
			<span v-else-if="savedText.length" class="text-tertiary text-xs" data-testid="attack-surface-settings-saved">
				<AttackSurfaceSegments :segments="savedText" />
			</span>
		</div>

		<!-- The approval an admin confirms before the first scan. -->
		<n-modal
			v-model:show="approvalOpen"
			preset="card"
			title="Switch on scanning"
			:style="{ width: 'min(560px, 96vw)' }"
			:mask-closable="!saving"
			:closable="!saving"
			data-testid="attack-surface-approval"
		>
			<div class="flex flex-col gap-4">
				<n-alert type="warning" :bordered="false">
					<span class="whitespace-pre-wrap" data-testid="attack-surface-approval-text">{{ data.approval.text }}</span>
				</n-alert>
				<ul class="text-secondary m-0 flex list-disc flex-col gap-1 pl-5 text-sm">
					<li v-for="line of scheduleLines" :key="line">{{ line }}</li>
				</ul>
				<n-checkbox v-model:checked="approved" data-testid="attack-surface-approval-confirm">
					The end customer approved this scanning.
				</n-checkbox>
				<span v-if="changed" class="text-tertiary text-xs">Your other changes to these settings are saved with it.</span>
				<span v-if="problem" class="text-error text-xs">{{ problem }}</span>
			</div>
			<template #footer>
				<div class="flex justify-end gap-2">
					<n-button :disabled="saving" @click="approvalOpen = false">Cancel</n-button>
					<n-button
						type="primary"
						:disabled="!approved || !!problem"
						:loading="saving"
						data-testid="attack-surface-approval-submit"
						@click="switchOn()"
					>
						Switch on
					</n-button>
				</div>
			</template>
		</n-modal>
	</section>
</template>

<script setup lang="ts">
import type { Segment } from "../attackSurface"
import type { SettingsDraft } from "./settingsForm"
import type { AttackSurfaceSettingsResponse } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import {
	NAlert,
	NButton,
	NCheckbox,
	NInput,
	NInputNumber,
	NModal,
	NPopconfirm,
	NSelect,
	NSwitch,
	NTag,
	useMessage
} from "naive-ui"
import { computed, reactive, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { timezoneOptions } from "@/components/socManagement/policies/calendar"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import { BLOCK_TEXT, customerState, dailyText, HOUR_OPTIONS, parsePorts, WEEKDAYS, weeklyText } from "../attackSurface"
import AttackSurfaceSegments from "../AttackSurfaceSegments.vue"
import { dateText } from "../format"
import {
	DAILY_HOURS_MAX,
	draftChanged,
	draftOf,
	draftProblem,
	MAX_RATE,
	nothingScheduled,
	updateOf,
	WEEKLY_HOURS_MAX,
	windowsOf
} from "./settingsForm"

const { customerCode, data, canEdit } = defineProps<{
	customerCode: string
	data: AttackSurfaceSettingsResponse
	canEdit: boolean
}>()
const emit = defineEmits<{
	(e: "saved", data: AttackSurfaceSettingsResponse): void
	(e: "stale"): void
}>()

const DAY_OPTIONS = WEEKDAYS.map((day, index) => ({ label: day, value: index }))

const message = useMessage()
const dFormats = useSettingsStore().dateFormat

const draft = reactive<SettingsDraft>(draftOf(data.settings))
const saving = ref(false)
const approvalOpen = ref(false)
const approved = ref(false)

const settings = computed(() => data.settings)
const zones = computed(() => timezoneOptions(draft.timezone))
const changed = computed(() => draftChanged(data.settings, draft))
const problem = computed(() => draftProblem(draft))
const portsProblem = computed(() => parsePorts(draft.extraPorts) === null)
// While nothing is saved, the backend still answers as if scanning were simply off.
const blocks = computed(() => (data.settings.enabled ? data.blocked_by.filter(block => block !== "customer_off") : []))
const state = computed(() => customerState({ set_up: data.settings.version > 0, blocked_by: data.blocked_by, scanning: false }))

/** Who confirmed the end customer's approval, and when. A username is a person's text, kept apart. */
const acknowledged = computed<Segment[]>(() => {
	const said = data.settings.acknowledgement
	if (!said) return []
	const parts: Segment[] = [{ text: "The end customer's approval was confirmed" }]
	if (said.username) parts.push({ text: " by " }, { text: said.username, untrusted: true })
	if (said.at) parts.push({ text: ` on ${dateText(said.at, dFormats.date)}` })
	parts.push({ text: "." })
	return parts
})

const savedText = computed<Segment[]>(() => {
	const current = data.settings
	if (!current.version) return [{ text: "Not saved yet: these are the defaults." }]
	if (!current.updated_at) return []
	const parts: Segment[] = [{ text: "Last saved" }]
	if (current.updated_by_username) parts.push({ text: " by " }, { text: current.updated_by_username, untrusted: true })
	parts.push({ text: ` on ${dateText(current.updated_at, dFormats.datetime)}` })
	return parts
})

const scheduleLines = computed(() => {
	const windows = windowsOf(draft)
	const lines: string[] = []
	if (draft.daily_enabled) lines.push(`Daily: ${dailyText(windows).toLowerCase()}`)
	if (draft.weekly_enabled) lines.push(`Weekly: ${weeklyText(windows)}, every TCP port`)
	if (draft.udp_enabled) lines.push("UDP: in the weekly window")
	if (!lines.length) lines.push("No scan is switched on yet: nothing would be scanned.")
	lines.push(`Times in ${windows.timezone}. A customer never scanned before starts with a small sample.`)
	return lines
})

function reset() {
	Object.assign(draft, draftOf(data.settings))
}

function openApproval() {
	approved.value = false
	approvalOpen.value = true
}

async function save(enabled: boolean, acknowledge?: number): Promise<boolean> {
	const body = updateOf(data.settings, draft, enabled, acknowledge)
	if (!body) {
		message.error(problem.value ?? "These settings can't be saved.")
		return false
	}
	saving.value = true
	try {
		const res = await Api.attackSurface.saveSettings(customerCode, body)
		message.success(res.data.message)
		emit("saved", res.data)
		return true
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The settings couldn't be saved.")
		if ((err as ApiError).response?.status === 409) emit("stale")
		return false
	} finally {
		saving.value = false
	}
}

async function switchOn() {
	if (await save(true, data.approval.version)) approvalOpen.value = false
}

// What was read again, or saved: the form starts from it.
watch(
	() => data,
	() => reset()
)
</script>
