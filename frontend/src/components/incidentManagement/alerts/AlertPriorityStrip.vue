<template>
	<section aria-label="Priority" class="@container border-border border-y py-4" data-testid="alert-priority">
		<div class="flex flex-col gap-3 @3xl:flex-row @3xl:items-stretch @3xl:gap-0">
			<div class="flex flex-col gap-3 @3xl:w-80 @3xl:shrink-0 @3xl:pr-8">
				<div class="flex items-center gap-3.5">
					<span class="text-secondary font-mono text-xs tracking-[0.2em] uppercase" :title="PRIORITY_HELP">
						Priority
					</span>
					<span
						class="font-mono text-3xl leading-none font-semibold tracking-tight"
						:style="{ color: PRIORITY_TONE[priority] }"
						:data-priority="priority"
						data-testid="priority-tag"
					>
						{{ priority }}
					</span>
					<span
						v-if="changeLabel"
						class="text-secondary inline-flex items-center gap-1 font-mono text-xs"
						role="img"
						:aria-label="changeLabel"
						:title="changeLabel"
						data-testid="priority-change"
						:data-change="change"
					>
						<Icon :name="change === 'raised' ? RaisedIcon : LoweredIcon" :size="12" />
						<span aria-hidden="true">from {{ base }}</span>
					</span>
				</div>

				<div
					role="img"
					:aria-label="scaleLabel"
					class="grid grid-cols-5 gap-1"
					data-testid="alert-priority-scale"
				>
					<div v-for="step of scale" :key="step.priority" class="flex flex-col gap-1.5" :data-step="step.kind">
						<span
							class="h-1 rounded-full"
							:class="{ 'border border-dashed': step.kind === 'base' }"
							:style="step.style"
						/>
						<span
							class="font-mono text-xs whitespace-nowrap"
							:class="step.kind === 'current' ? 'text-default font-semibold' : 'text-secondary'"
						>
							{{ step.priority }}
						</span>
					</div>
				</div>
			</div>

			<p
				v-if="reason"
				class="text-default border-border m-0 text-sm leading-relaxed @3xl:flex-1 @3xl:self-center @3xl:border-l @3xl:px-8"
				data-testid="alert-priority-reason"
			>
				{{ reason }}
			</p>

			<dl
				class="border-border m-0 grid grid-cols-[auto_1fr] items-baseline gap-x-4 gap-y-1.5 border-t pt-2.5 text-sm @3xl:self-center @3xl:border-t-0 @3xl:border-l @3xl:pt-0 @3xl:pl-8"
				data-testid="alert-priority-facts"
			>
				<dt class="text-secondary font-mono text-[10px] tracking-[0.2em] uppercase">Base</dt>
				<dd class="m-0 font-mono whitespace-nowrap">
					{{ base }}
					<template v-if="severity">· {{ severity }}</template>
				</dd>
				<dt class="text-secondary font-mono text-[10px] tracking-[0.2em] uppercase">Asset</dt>
				<dd class="m-0 font-mono whitespace-nowrap" :style="assetTone ? { color: assetTone } : undefined">
					{{ assetLabel }}
				</dd>
			</dl>
		</div>
	</section>
</template>

<script setup lang="ts">
// An alert's priority on its page (#1412): the priority large, the P1–P5 scale with the step an asset's
// criticality moved it from, why, and what it was worked out from (the severity's priority and the deciding
// asset's criticality). One row of three columns where there is room, stacked where there isn't.
import type { AssetCriticality } from "@/types/agents"
import type { AlertPriority, AlertPriorityChange, AlertSeverity } from "@/types/incidentManagement/alerts"
import { computed } from "vue"
import { criticalityLabel, criticalityTone } from "@/components/agents/assetContext/criticality"
import Icon from "@/components/common/Icon.vue"
import { basePriority, PRIORITIES, PRIORITY_HELP, PRIORITY_TONE, priorityChangeLabel } from "./priority"

const {
	priority,
	change = null,
	reason = null,
	severity = null,
	assetCriticality = null
} = defineProps<{
	priority: AlertPriority
	change?: AlertPriorityChange | null
	reason?: string | null
	severity?: AlertSeverity | null
	assetCriticality?: AssetCriticality | null
}>()

const RaisedIcon = "carbon:arrow-up"
const LoweredIcon = "carbon:arrow-down"

const changeLabel = computed(() => priorityChangeLabel(change))
const base = computed(() => basePriority(priority, change))

const scale = computed(() =>
	PRIORITIES.map(step => {
		const kind = step === priority ? "current" : step === base.value ? "base" : "other"
		const style =
			kind === "current"
				? { backgroundColor: PRIORITY_TONE[step] }
				: kind === "base"
					? { borderColor: PRIORITY_TONE[step] }
					: { backgroundColor: "var(--border-color)" }
		return { priority: step, kind, style }
	})
)

const scaleLabel = computed(() => {
	const position = `${priority}, ${PRIORITIES.indexOf(priority) + 1} of ${PRIORITIES.length}`
	return changeLabel.value ? `Priority ${position}; ${changeLabel.value.toLowerCase()}, from ${base.value}` : `Priority ${position}`
})

const assetLabel = computed(() => criticalityLabel(assetCriticality))
const assetTone = computed(() => criticalityTone(assetCriticality))
</script>
