<template>
	<div v-if="model" class="rb-recover-banner" role="status">
		<div class="rb-recover-head" :data-waiting="model.waiting || undefined">
			<!-- SB-15: a run that only waits for a User Input answer in Shuffle carries the waiting icon -->
			<Icon :name="model.waiting ? WAITING_INPUT_VIEW.icon : 'carbon:warning-alt'" :size="14" />
			<strong>{{ model.headline }}</strong>
		</div>
		<p class="rb-recover-text">{{ model.detail }}</p>
		<p v-if="model.blockedText" class="rb-recover-blocked">{{ model.blockedText }}</p>
		<ul v-if="model.reasons.length" class="rb-recover-reasons">
			<li v-for="(reason, i) in model.reasons" :key="i">
				<span>{{ reason.text }}</span>
				<span v-if="reason.blocks.length" class="rb-recover-blocks">
					<button v-for="b in reason.blocks" :key="b.id" type="button" class="rb-rec-block" @click="selectBlock(b.id)">
						<Breakable :text="b.label" />
					</button>
				</span>
			</li>
		</ul>
		<div class="rb-recover-actions">
			<n-button
				v-if="model.canResume"
				size="tiny"
				type="warning"
				:loading="deciding?.kind === 'resume'"
				:disabled="!!deciding"
				@click="resume"
			>
				<template #icon><Icon name="carbon:play-filled-alt" :size="13" /></template>
				Resume
			</n-button>
			<n-button size="tiny" tertiary :disabled="!!deciding" @click="checkAgain">
				<template #icon><Icon name="carbon:renew" :size="13" /></template>
				Check again
			</n-button>
		</div>
	</div>
</template>

<script setup lang="ts">
// D34: the permanent banner an interrupted run carries for as long as it is the run on screen (R18), worded by what
// interrupted it (`interrupted_by`). Resume shows only when the server says this caller may resume (`can_resume`);
// otherwise it says why from `needs_settle`, `waiting_for_lock` and `still_finishing`, naming each block by its label
// (a button that selects it and reveals the pane its Re-run / Skip card is in, so the card is one click away). Text is runRecovery.interruptedBanner's.
import { NButton } from "naive-ui"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import Breakable from "./Breakable.vue"
import { recoveryModel } from "./noticeStack"
import { WAITING_INPUT_VIEW } from "./shuffleWaiting"

// Read defensively: a partial context (a spec's stub) renders nothing.
const ctx = useBuilderContext()
const deciding = computed(() => ctx.deciding?.value ?? null)
// RB-28D: a run the analyst may no longer view offers no Resume or Check again (RunUnavailableNotice says why).
// RB-41: the same model the top bar's notice stack counts (noticeStack.recoveryModel).
const model = computed(() =>
	recoveryModel(ctx.runStatus?.value, ctx.runId?.value, !!ctx.runUnavailableNotice?.value, id => ctx.runBlockLabel?.(id) ?? id)
)

function resume() {
	ctx.resumeRun?.()
}
function checkAgain() {
	ctx.refreshRun?.()
}
// Selects the block and shows the pane its card is in (selectRecoveryBlock); an older context only selects it.
function selectBlock(id: string) {
	if (ctx.selectRecoveryBlock) ctx.selectRecoveryBlock(id)
	else ctx.selectLogBlock?.(id)
}
</script>

<style scoped lang="scss">
.rb-recover-banner {
	display: flex;
	flex-direction: column;
	gap: 4px;
	padding: 7px 14px;
	font-size: 12px;
	line-height: 1.45;
	border-bottom: 1px solid var(--rb-line);
	overflow-wrap: anywhere;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	box-shadow: inset 3px 0 0 var(--warning-color);
	.rb-recover-head {
		display: flex;
		align-items: flex-start;
		gap: 7px;
		font-weight: 600;
		> :first-child {
			flex-shrink: 0;
			margin-top: 2px;
		}
	}
	.rb-recover-text {
		margin: 0;
		color: var(--rb-fg-2);
	}
	.rb-recover-blocked {
		margin: 0;
		font-weight: 600;
	}
	.rb-recover-reasons {
		margin: 0;
		padding-left: 18px;
		color: var(--rb-fg);
		li + li {
			margin-top: 2px;
		}
	}
	.rb-recover-blocks {
		display: inline-flex;
		flex-wrap: wrap;
		gap: 4px;
		margin-left: 6px;
	}
	.rb-rec-block {
		padding: 0 7px;
		border: 1px solid var(--rb-line);
		border-radius: 999px;
		background: var(--rb-surface);
		color: var(--rb-ink-primary);
		font-size: 11.5px;
		font-weight: 600;
		cursor: pointer;
		text-align: left;
		overflow-wrap: anywhere;
		&:hover {
			border-color: var(--primary-color);
		}
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 1px;
		}
	}
	.rb-recover-actions {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		margin-top: 2px;
	}
}
</style>
