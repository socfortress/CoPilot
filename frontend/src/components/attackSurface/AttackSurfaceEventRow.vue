<template>
	<li class="grid grid-cols-1 gap-x-4 gap-y-1 px-4 py-2.5 sm:grid-cols-[9.5rem_minmax(0,1fr)]" :data-testid="`attack-surface-event-${event.id}`">
		<span class="text-tertiary text-xs" :title="dateText(event.observed_at, dFormats.datetimesec)">
			{{ dateText(event.observed_at, dFormats.datetime) }}
		</span>
		<span class="flex min-w-0 flex-col gap-1">
			<span class="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-sm">
				<n-tag :type="EVENT_TAGS[event.kind]" size="tiny" round :bordered="false">{{ EVENT_LABELS[event.kind] }}</n-tag>
				<n-tag v-if="event.baseline" size="tiny" round :bordered="false" title="What the first scan that looked here found">
					first look
				</n-tag>
				<button
					v-if="showAsset"
					type="button"
					class="text-primary font-mono text-xs break-all hover:underline"
					:data-testid="`attack-surface-event-asset-${event.id}`"
					@click="emit('open-asset', event.asset.id)"
				>
					<AttackSurfaceText :text="event.asset.value" />
				</button>
			</span>
			<span class="text-default min-w-0 text-sm break-words">
				<AttackSurfaceSegments :segments="eventSegments(event)" />
			</span>
			<span v-if="event.actor_username" class="text-tertiary text-xs">
				by
				<AttackSurfaceText :text="event.actor_username" />
			</span>
		</span>
	</li>
</template>

<script setup lang="ts">
import type { AttackSurfaceEvent } from "@/types/attack-surface"
import { NTag } from "naive-ui"
import { useSettingsStore } from "@/stores/settings"
import { EVENT_LABELS, EVENT_TAGS, eventSegments } from "./attackSurface"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText } from "./format"

const { event, showAsset = false } = defineProps<{
	event: AttackSurfaceEvent
	/** Name the asset, as a list of every asset's changes does. */
	showAsset?: boolean
}>()
const emit = defineEmits<{ (e: "open-asset", assetId: number): void }>()

const dFormats = useSettingsStore().dateFormat
</script>
