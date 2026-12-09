<template>
	<div v-if="model" class="rb-wait-banner" data-testid="rb-run-waiting">
		<!-- Only the title is live: it is announced when the run starts or stops waiting, never at each 30 s read. -->
		<div class="rb-wait-head" role="status">
			<Icon name="carbon:time" :size="14" />
			<strong>{{ model.title }}</strong>
		</div>
		<p class="rb-wait-text">{{ model.detail }}</p>
		<p v-if="readFailed" class="rb-wait-failed" role="alert" data-testid="rb-run-waiting-failed">
			Couldn't read the run. It is tried again in 30 seconds; Refresh tries now.
		</p>
		<div class="rb-wait-actions">
			<span class="rb-wait-read">Last read at {{ readAt }}</span>
			<n-button
				size="tiny"
				tertiary
				:loading="refreshing"
				:disabled="!!deciding || refreshing"
				data-testid="rb-run-waiting-refresh"
				@click="refresh"
			>
				<template #icon><Icon name="carbon:renew" :size="13" /></template>
				Refresh
			</n-button>
		</div>
	</div>
</template>

<script setup lang="ts">
// CF-D1: the banner a run waiting on a person (an approval or an answer) carries while it is the run on screen. Someone
// may decide from their own session, so the builder reads the run again every 30 seconds while the tab is in view;
// Refresh reads it at once (a GET, never a decision). Text is runState.waitingBanner's.
import { NButton } from "naive-ui"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { waitingModel } from "./noticeStack"

// Read defensively: a partial context (a spec's stub) renders nothing.
const ctx = useBuilderContext()
const deciding = computed(() => ctx.deciding?.value ?? null)
const refreshing = computed(() => !!ctx.waitRefreshing?.value)
const readFailed = computed(() => !!ctx.waitReadFailed?.value)
// RB-28D: a run the analyst may no longer view waits on nothing here (its timer is stopped; RunUnavailableNotice says why)
// RB-41: the same model the top bar's notice stack counts (noticeStack.waitingModel)
const model = computed(() => waitingModel(ctx.runStatus?.value ?? null, ctx.runId?.value ?? null, !!ctx.runUnavailableNotice?.value))
const readAt = computed(() => {
	const at = ctx.lastPollAt?.value
	return typeof at === "number" && Number.isFinite(at) ? new Date(at).toLocaleTimeString() : "—"
})

function refresh() {
	ctx.refreshRun?.()
}
</script>

<style scoped lang="scss">
.rb-wait-banner {
	display: flex;
	flex-direction: column;
	gap: 4px;
	padding: 7px 14px;
	font-size: 12px;
	line-height: 1.45;
	border-bottom: 1px solid var(--rb-line);
	overflow-wrap: anywhere;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) 10%, transparent);
	box-shadow: inset 3px 0 0 var(--warning-color);
	.rb-wait-head {
		display: flex;
		align-items: flex-start;
		gap: 7px;
		font-weight: 600;
		> :first-child {
			flex-shrink: 0;
			margin-top: 2px;
		}
	}
	.rb-wait-text {
		margin: 0;
		color: var(--rb-fg-2);
	}
	.rb-wait-actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px;
		margin-top: 2px;
	}
	.rb-wait-failed {
		margin: 0;
		font-weight: 600;
		color: var(--rb-ink-error);
	}
	.rb-wait-read {
		color: var(--rb-fg-2);
	}
}
</style>
