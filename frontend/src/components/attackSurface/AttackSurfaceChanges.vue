<template>
	<div class="flex flex-col gap-3 pt-2" data-testid="attack-surface-changes">
		<div class="flex flex-wrap items-center gap-2">
			<n-select
				v-model:value="kinds"
				:options="KIND_OPTIONS"
				multiple
				clearable
				size="small"
				max-tag-count="responsive"
				placeholder="Every kind of change"
				class="w-80!"
				aria-label="Kind of change"
			/>
			<n-checkbox v-model:checked="baseline" size="small" data-testid="attack-surface-changes-baseline">
				With what first looks found
			</n-checkbox>
		</div>

		<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>

		<section class="border-default bg-default overflow-hidden rounded-lg border" :aria-busy="loading">
			<header class="bg-secondary border-default flex flex-wrap items-baseline justify-between gap-2 border-b px-4 py-2">
				<span :class="SECTION_LABEL">What changed, newest first</span>
			</header>
			<div v-if="loading && !events.length" class="flex flex-col gap-2 p-3">
				<n-skeleton v-for="n of 4" :key="n" :height="36" :sharp="false" class="rounded-md" />
			</div>
			<n-empty
				v-else-if="!events.length && !error"
				:description="baseline ? 'Nothing found yet' : 'Nothing has changed since the first looks'"
				class="py-10"
			/>
			<ol v-else class="divide-border m-0 flex list-none flex-col divide-y p-0">
				<AttackSurfaceEventRow
					v-for="event of events"
					:key="event.id"
					:event
					show-asset
					@open-asset="emit('open-asset', $event)"
				/>
			</ol>
			<div v-if="more" class="border-default flex justify-center border-t px-4 py-2">
				<n-button size="small" secondary :loading data-testid="attack-surface-changes-more" @click="loadMore()">
					Show older changes
				</n-button>
			</div>
		</section>
	</div>
</template>

<script setup lang="ts">
import type { AttackSurfaceEvent, EventKind } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NCheckbox, NEmpty, NSelect, NSkeleton } from "naive-ui"
import { onBeforeMount, ref, watch } from "vue"
import Api from "@/api"
import { SECTION_LABEL } from "@/components/common/section-label"
import { getApiErrorMessage } from "@/utils"
import { EVENT_KINDS, EVENT_LABELS } from "./attackSurface"
import AttackSurfaceEventRow from "./AttackSurfaceEventRow.vue"
import { useLatest } from "./useLatest"

const { customerCode, reloadKey } = defineProps<{ customerCode: string; reloadKey: number }>()
const emit = defineEmits<{ (e: "open-asset", assetId: number): void }>()

const PAGE_SIZE = 50
const KIND_OPTIONS = EVENT_KINDS.map(kind => ({ label: EVENT_LABELS[kind], value: kind }))

const latest = useLatest()
const loading = ref(false)
const error = ref<string | null>(null)
const events = ref<AttackSurfaceEvent[]>([])
const more = ref(false)
const kinds = ref<EventKind[]>([])
const baseline = ref(false)

async function load(append = false) {
	loading.value = true
	try {
		const before = append ? events.value.at(-1)?.id : undefined
		const res = await latest.run(signal =>
			Api.attackSurface.getEvents(
				{ customer_codes: [customerCode], kind: kinds.value, baseline: baseline.value, before, limit: PAGE_SIZE },
				signal
			)
		)
		if (!res) return
		events.value = append ? [...events.value, ...res.data.events] : res.data.events
		more.value = res.data.more
		error.value = null
	} catch (err) {
		error.value = getApiErrorMessage(err as ApiError) || "The changes couldn't be read."
	} finally {
		if (!latest.busy()) loading.value = false
	}
}

function loadMore() {
	void load(true)
}

watch([kinds, baseline], () => void load())
watch(
	() => reloadKey,
	() => void load()
)

onBeforeMount(() => {
	void load()
})
</script>
