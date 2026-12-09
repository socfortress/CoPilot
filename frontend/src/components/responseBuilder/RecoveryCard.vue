<template>
	<div v-if="view.show" class="rb-recovery" role="group" :data-waiting="view.waiting ? 'true' : undefined" :aria-label="view.headline">
		<div class="rb-recovery-head">
			<!-- SB-15: a block waiting for a User Input answer in Shuffle reads as waiting (icon plus word), never as a failure -->
			<Icon :name="view.waiting ? 'carbon:help-filled' : 'carbon:warning-alt'" :size="14" />
			<span>{{ view.headline }}</span>
			<span v-if="view.attempt" class="rb-recovery-attempt">
				<Icon name="carbon:repeat" :size="12" />
				{{ view.attempt }}
			</span>
		</div>
		<p v-if="view.cause" class="rb-recovery-text">{{ view.cause }}</p>
		<p class="rb-recovery-text">{{ view.detail }}</p>
		<p v-if="view.note" class="rb-recovery-note">{{ view.note }}</p>
		<!-- SB-7: a for-each Shuffle block is never checked in Shuffle (a read has nothing to settle): the server's reason -->
		<p v-if="view.notCheckable" class="rb-recovery-note">{{ view.notCheckable }}</p>
		<p v-if="view.rerunBudget" class="rb-recovery-note" data-test="rerun-budget">{{ view.rerunBudget }}</p>
		<div v-if="view.rerun || view.skip || view.checkShuffle" class="rb-recovery-actions">
			<n-button
				v-if="view.rerun"
				size="small"
				type="warning"
				:loading="isSettling('rerun')"
				:disabled="!!deciding"
				@click="settle('rerun')"
			>
				<template #icon><Icon name="carbon:renew" :size="14" /></template>
				{{ view.rerunLabel }}
			</n-button>
			<n-button v-if="view.skip" size="small" tertiary :loading="isSettling('skip')" :disabled="!!deciding" @click="settle('skip')">
				<template #icon><Icon name="carbon:skip-forward" :size="14" /></template>
				Skip
			</n-button>
			<!-- SB-3: one read of Shuffle's own record of the run; nothing runs again -->
			<n-button
				v-if="view.checkShuffle"
				size="small"
				secondary
				:loading="isChecking"
				:disabled="!!deciding"
				@click="checkShuffle"
			>
				<template #icon><Icon name="carbon:flow-connection" :size="14" /></template>
				{{ SHUFFLE_CHECK_LABEL }}
			</n-button>
		</div>
		<!-- the live region is always there, so a screen reader announces the answer when it appears inside it -->
		<div class="rb-recovery-live" role="status" aria-live="polite">
			<p v-if="checkNote" class="rb-recovery-check" :class="`tone-${checkNote.tone}`">{{ visibleText(checkNote.text) }}</p>
		</div>
		<!-- SB-28D: what Shuffle recorded about this block's run (read only, asked only once opened) -->
		<ShuffleNotifications v-if="notif" mode="run" :customer="notif.customer" :match="notif.match" />
	</div>
	<!-- SB-28D: a failed Shuffle block without the card (nothing to settle or check) still gets its notifications -->
	<div v-else-if="notif" class="rb-recovery-notif" data-test="recovery-notifications">
		<ShuffleNotifications mode="run" :customer="notif.customer" :match="notif.match" />
	</div>
</template>

<script setup lang="ts">
// D34: the card an interrupted block carries (R18), on a top-level block's inspector and on a sub-playbook's inner
// rows alike (through NodeCards, so an inner `sp/x` id is settled through the same path). It says whether the block
// may have run, why it stopped, what Re-run / Skip would do, and offers only the outcomes the server lists for this
// caller (`can_settle` + `settle_outcomes`). The click opens a confirmation (useBuilder.settleBlock); nothing is
// retried by itself. All logic is runRecovery.recoveryCardView; every text is bound as text.
// SB-3: a Shuffle block that may have run (interrupted, or an error that may have run) also offers "Check in Shuffle"
// when the server lists it for this caller (`can_check_shuffle`): one read of Shuffle's own record, never a re-run.
// The server's answer (or refusal) is shown under the buttons as text while the block is still as it was read.
// SB-28D: a Shuffle action or workflow block that failed also offers "Recent Shuffle notifications for this run": the
// run's customer's Shuffle notifications, read only on request and filtered here to this block's run (its execution
// ids, else its workflow). Shown inside the card when it shows, else on its own; never on a dry run or without the
// run's customer (the editor's customer is never used here).
import type { PlaybookNodeRun, PlaybookSettleOutcome } from "@/types/playbooks.d"
import { NButton } from "naive-ui"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { recoveryCardView } from "./runRecovery"
import { SHUFFLE_CHECK_LABEL } from "./shuffle"
import { runNotificationMatch } from "./shuffleNotifications"
import ShuffleNotifications from "./ShuffleNotifications.vue"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	nodeId: string
	result: PlaybookNodeRun
	risk?: string | null
}>()

// Read defensively: a partial context (a spec's stub) renders the card without its buttons' state.
const ctx = useBuilderContext()
const deciding = computed(() => ctx.deciding?.value ?? null)
const checkNote = computed(() => ctx.shuffleCheckNote?.(props.nodeId) ?? null)
const view = computed(() =>
	recoveryCardView(props.result, {
		risk: props.risk,
		runStatus: ctx.runStatus?.value?.status ?? null,
		dryRun: ctx.runStatus?.value?.dry_run === true,
		hasCheckNote: !!checkNote.value
	})
)
/** SB-28D: the run's own customer and what picks this block's run out of its notifications; null: no section. */
const notif = computed(() => {
	const st = ctx.runStatus?.value
	const customer = st?.customer_code
	if (!st || st.dry_run === true || typeof customer !== "string" || !customer.trim()) return null
	const match = runNotificationMatch(props.result.node_type, props.result.status, props.result.data)
	return match ? { customer, match } : null
})
const isChecking = computed(() => {
	const d = deciding.value
	return !!d && d.kind === "shuffle_check" && d.nodeId === props.nodeId
})

function isSettling(outcome: PlaybookSettleOutcome): boolean {
	const d = deciding.value
	return !!d && d.kind === "settle" && d.nodeId === props.nodeId && d.option === outcome
}
function settle(outcome: PlaybookSettleOutcome) {
	ctx.settleBlock?.(props.nodeId, outcome)
}
function checkShuffle() {
	ctx.checkShuffle?.(props.nodeId)
}
</script>

<style scoped lang="scss">
.rb-recovery {
	margin: 10px 0;
	padding: 10px 11px;
	border: 1px dashed var(--warning-color);
	border-radius: 8px;
	background: color-mix(in srgb, var(--warning-color) 7%, transparent);
	overflow-wrap: anywhere;
	.rb-recovery-head {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		gap: 6px;
		min-width: 0;
		font-size: 12px;
		font-weight: 700;
		line-height: 1.45;
		color: var(--rb-ink-warning);
		margin-bottom: 6px;
	}
	.rb-recovery-attempt {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		padding: 0 7px;
		border-radius: 999px;
		background: color-mix(in srgb, var(--warning-color) 14%, transparent);
		font-size: 11px;
		font-weight: 600;
	}
	.rb-recovery-text {
		margin: 0 0 6px;
		font-size: 11.5px;
		line-height: 1.45;
		color: var(--rb-fg-2);
	}
	.rb-recovery-note {
		margin: 0 0 6px;
		font-size: 11.5px;
		line-height: 1.45;
		font-weight: 600;
		color: var(--rb-fg);
	}
	.rb-recovery-actions {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		margin-top: 4px;
	}
	.rb-recovery-check {
		margin: 8px 0 0;
		font-size: 11.5px;
		line-height: 1.45;
		color: var(--rb-fg);
		overflow-wrap: anywhere;
		&.tone-warning { color: var(--rb-ink-warning); }
		&.tone-error { color: var(--rb-ink-error); }
	}
}
.rb-recovery-notif {
	margin: 10px 0;
}
</style>
