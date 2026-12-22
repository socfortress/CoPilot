<template>
	<section class="border-default bg-default flex flex-col overflow-hidden rounded-lg border" data-testid="attack-surface-exclusions">
		<header class="bg-secondary border-default flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-3">
			<div class="flex min-w-0 flex-col gap-0.5">
				<span class="text-default font-semibold">Exclusions</span>
				<span class="text-secondary text-xs">
					Never scanned, whatever the seeds lead to: a fragile device, a supplier's server, a range the customer is
					moving out of.
				</span>
			</div>
			<span v-if="limit" class="text-tertiary ml-auto text-xs">{{ exclusions.length }} of {{ limit }}</span>
		</header>

		<div class="flex flex-col gap-4 px-4 py-4">
			<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>

			<form v-if="canEdit" class="grid gap-2 sm:grid-cols-[11rem_minmax(0,1fr)]" @submit.prevent="add()">
				<n-select
					v-model:value="form.kind"
					:options="KIND_OPTIONS"
					size="small"
					aria-label="Kind of exclusion"
					data-testid="attack-surface-exclusion-kind"
				/>
				<n-input
					v-model:value="form.target"
					size="small"
					:maxlength="300"
					:placeholder="form.kind === 'range' ? '203.0.113.10' : 'legacy.example.com'"
					aria-label="What is excluded"
					data-testid="attack-surface-exclusion-target"
				/>
				<span class="text-tertiary text-xs sm:col-span-2">{{ EXCLUSION_KIND_HINTS[form.kind] }}</span>
				<n-input
					v-model:value="form.reason"
					size="small"
					:maxlength="500"
					placeholder="Why: a printer that falls over when scanned"
					aria-label="Why"
					class="sm:col-span-2"
					data-testid="attack-surface-exclusion-reason"
				/>
				<div class="flex flex-wrap items-center gap-2 sm:col-span-2">
					<n-date-picker
						v-model:value="form.expiresAt"
						type="datetime"
						size="small"
						clearable
						placeholder="Until (optional)"
						:is-date-disabled="inThePast"
						aria-label="Until"
						class="w-56!"
					/>
					<n-button
						attr-type="submit"
						type="primary"
						size="small"
						:disabled="!form.target.trim() || !form.reason.trim() || full"
						:loading="adding"
						data-testid="attack-surface-exclusion-add"
					>
						<template #icon><Icon :name="AddIcon" /></template>
						Exclude
					</n-button>
					<span v-if="full" class="text-warning text-xs">This customer has as many exclusions as it may.</span>
				</div>
			</form>

			<div v-if="loading && !exclusions.length" class="flex flex-col gap-2">
				<n-skeleton v-for="n of 2" :key="n" :height="48" :sharp="false" class="rounded-md" />
			</div>
			<span v-else-if="!exclusions.length && !error" class="text-tertiary text-xs">Nothing excluded.</span>
			<ul v-else class="border-default divide-border m-0 flex list-none flex-col divide-y overflow-hidden rounded-lg border p-0">
				<li
					v-for="exclusion of exclusions"
					:key="exclusion.id"
					class="flex flex-col gap-1 px-3 py-2.5"
					:class="exclusion.expired ? 'opacity-60' : ''"
					:data-testid="`attack-surface-exclusion-${exclusion.id}`"
				>
					<div class="flex flex-wrap items-center gap-2">
						<n-tag size="tiny" round :bordered="false">{{ EXCLUSION_KIND_LABELS[exclusion.kind] }}</n-tag>
						<span class="text-default min-w-0 font-mono text-sm break-all"><AttackSurfaceText :text="exclusion.target" /></span>
						<n-tag v-if="exclusion.expired" size="tiny" round :bordered="false">expired: no longer applies</n-tag>
						<span v-else-if="exclusion.expires_at" class="text-tertiary text-xs">
							until {{ dateText(exclusion.expires_at, dFormats.datetime) }}
						</span>
						<n-popconfirm v-if="canEdit" positive-text="Remove" negative-text="Keep it" @positive-click="remove(exclusion)">
							<template #trigger>
								<n-button
									size="tiny"
									quaternary
									type="error"
									class="ml-auto"
									:loading="removing === exclusion.id"
									:data-testid="`attack-surface-exclusion-remove-${exclusion.id}`"
								>
									Remove
								</n-button>
							</template>
							<div class="max-w-72">The next scan may look at it again, if a seed leads to it.</div>
						</n-popconfirm>
					</div>
					<span class="text-secondary text-xs break-words"><AttackSurfaceText :text="exclusion.reason" /></span>
					<span class="text-tertiary text-2xs"><AttackSurfaceSegments :segments="addedText(exclusion)" /></span>
				</li>
			</ul>
		</div>
	</section>
</template>

<script setup lang="ts">
import type { Segment } from "../attackSurface"
import type { AttackSurfaceExclusion, ExclusionKind } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NDatePicker, NInput, NPopconfirm, NSelect, NSkeleton, NTag, useMessage } from "naive-ui"
import { computed, reactive, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import AttackSurfaceSegments from "../AttackSurfaceSegments.vue"
import AttackSurfaceText from "../AttackSurfaceText.vue"
import { dateText } from "../format"
import { EXCLUSION_KIND_HINTS, EXCLUSION_KIND_LABELS } from "./seeds"

const { customerCode, canEdit } = defineProps<{ customerCode: string; canEdit: boolean }>()
const emit = defineEmits<{ (e: "changed"): void }>()

const AddIcon = "carbon:add"
const KIND_OPTIONS = (Object.keys(EXCLUSION_KIND_LABELS) as ExclusionKind[]).map(kind => ({
	label: EXCLUSION_KIND_LABELS[kind],
	value: kind
}))
const DAY_MS = 24 * 3600 * 1000

const message = useMessage()
const dFormats = useSettingsStore().dateFormat

const loading = ref(false)
const error = ref<string | null>(null)
const exclusions = ref<AttackSurfaceExclusion[]>([])
const limit = ref(0)
const adding = ref(false)
const removing = ref<number | null>(null)
const form = reactive<{ kind: ExclusionKind; target: string; reason: string; expiresAt: number | null }>({
	kind: "range",
	target: "",
	reason: "",
	expiresAt: null
})

const full = computed(() => limit.value > 0 && exclusions.value.length >= limit.value)

/** A day before today can't be picked; a time earlier today is the backend's to refuse. */
function inThePast(timestamp: number): boolean {
	return timestamp < Date.now() - DAY_MS
}

/** Who added it, and when. A username is a person's text, kept apart. */
function addedText(exclusion: AttackSurfaceExclusion): Segment[] {
	const parts: Segment[] = [{ text: "Added" }]
	if (exclusion.created_by_username) parts.push({ text: " by " }, { text: exclusion.created_by_username, untrusted: true })
	parts.push({ text: ` on ${dateText(exclusion.created_at, dFormats.date)}` })
	return parts
}

async function load() {
	loading.value = true
	try {
		const res = await Api.attackSurface.getExclusions(customerCode)
		exclusions.value = res.data.exclusions
		limit.value = res.data.limit
		error.value = null
	} catch (err) {
		error.value = getApiErrorMessage(err as ApiError) || "The exclusions couldn't be read."
	} finally {
		loading.value = false
	}
}

async function add() {
	if (!form.target.trim() || !form.reason.trim() || adding.value) return
	adding.value = true
	try {
		const res = await Api.attackSurface.addExclusion(customerCode, {
			kind: form.kind,
			target: form.target.trim(),
			reason: form.reason.trim(),
			// An aware time: the browser's own offset travels with it.
			expires_at: form.expiresAt === null ? null : new Date(form.expiresAt).toISOString()
		})
		message.success(res.data.message)
		form.target = ""
		form.reason = ""
		form.expiresAt = null
		await load()
		emit("changed")
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The exclusion couldn't be added.")
	} finally {
		adding.value = false
	}
}

async function remove(exclusion: AttackSurfaceExclusion) {
	removing.value = exclusion.id
	try {
		const res = await Api.attackSurface.deleteExclusion(customerCode, exclusion.id)
		message.success(res.data.message)
		await load()
		emit("changed")
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The exclusion couldn't be removed.")
	} finally {
		removing.value = null
	}
}

watch(
	() => customerCode,
	() => {
		exclusions.value = []
		void load()
	},
	{ immediate: true }
)
</script>
