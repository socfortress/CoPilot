<template>
	<div v-if="view.show" class="rb-recovery" role="group" :data-waiting="view.waiting ? 'true' : undefined" :aria-label="view.headline">
		<div class="rb-recovery-main">
			<div class="rb-recovery-body">
				<div class="rb-recovery-head">
					<!-- SB-15: a block waiting for a User Input answer in Shuffle reads as waiting (icon plus word), never as a failure -->
					<span class="rb-recovery-glyph"><Icon :name="view.waiting ? 'carbon:help-filled' : 'carbon:warning-alt'" :size="15" /></span>
					<span class="rb-recovery-title">
						<span v-if="label" class="rb-recovery-name"><Breakable :text="label" /> · </span>{{ view.headline }}
					</span>
					<span v-if="view.attempt" class="rb-recovery-attempt">
						<Icon name="carbon:repeat" :size="12" />
						{{ view.attempt }}
					</span>
				</div>
				<p v-if="view.cause" class="rb-recovery-text">{{ view.cause }}</p>
			</div>
			<div v-if="view.rerun || view.skip || view.checkShuffle" class="rb-recovery-actions">
				<DecisionButton v-if="view.rerun" small icon="carbon:renew" :loading="isSettling('rerun')" :disabled="!!deciding" @click="settle('rerun')">
					{{ view.rerunLabel }}
				</DecisionButton>
				<DecisionButton
					v-if="view.skip"
					small
					tone="ter"
					icon="carbon:skip-forward"
					:loading="isSettling('skip')"
					:disabled="!!deciding"
					@click="settle('skip')"
				>
					Skip
				</DecisionButton>
				<!-- SB-3: one read of Shuffle's own record of the run; nothing runs again -->
				<DecisionButton
					v-if="view.checkShuffle"
					small
					tone="ter"
					icon="carbon:flow-connection"
					:loading="isChecking"
					:disabled="!!deciding"
					@click="checkShuffle"
				>
					{{ SHUFFLE_CHECK_LABEL }}
				</DecisionButton>
			</div>
			<!-- what the choices do, and why one is missing: under the actions -->
			<div class="rb-recovery-after">
				<p class="rb-recovery-text">{{ view.detail }}</p>
				<p v-if="view.note" class="rb-recovery-note">{{ view.note }}</p>
				<!-- SB-7: a for-each Shuffle block is never checked in Shuffle (a read has nothing to settle): the server's reason -->
				<p v-if="view.notCheckable" class="rb-recovery-note">{{ view.notCheckable }}</p>
				<p v-if="view.rerunBudget" class="rb-recovery-note" data-test="rerun-budget">{{ view.rerunBudget }}</p>
				<!-- the live region is always there, so a screen reader announces the answer when it appears inside it -->
				<div class="rb-recovery-live" role="status" aria-live="polite">
					<p v-if="checkNote" class="rb-recovery-check" :class="`tone-${checkNote.tone}`">{{ visibleText(checkNote.text) }}</p>
				</div>
				<!-- SB-28D: what Shuffle recorded about this block's run (read only, asked only once opened) -->
				<ShuffleNotifications v-if="notif" mode="run" :customer="notif.customer" :match="notif.match" />
			</div>
		</div>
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
// Drawn as the run's decision card (decisionCard.scss): what happened and why, the small actions, and under them
// what each choice does and why one is missing.
import type { PlaybookNodeRun, PlaybookSettleOutcome } from "@/types/playbooks.d"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import Breakable from "./Breakable.vue"
import DecisionButton from "./DecisionButton.vue"
import { recoveryCardView } from "./runRecovery"
import { SHUFFLE_CHECK_LABEL } from "./shuffle"
import { runNotificationMatch } from "./shuffleNotifications"
import ShuffleNotifications from "./ShuffleNotifications.vue"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	nodeId: string
	result: PlaybookNodeRun
	risk?: string | null
	/** The block's name, before the headline in the card's first line. */
	label?: string | null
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
@use "./decisionCard" as dc;

.rb-recovery {
	@include dc.card;
	.rb-recovery-main {
		@include dc.main;
	}
	.rb-recovery-body {
		@include dc.text;
	}
	.rb-recovery-actions {
		@include dc.actions;
	}
	.rb-recovery-after {
		@include dc.after;
		gap: 6px;
	}
	.rb-recovery-head {
		@include dc.head;
	}
	.rb-recovery-glyph {
		@include dc.glyph;
	}
	.rb-recovery-title {
		@include dc.title;
	}
	.rb-recovery-attempt {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		flex: none;
		min-height: 20px;
		padding: 1px 7px;
		border-radius: var(--rb-rs);
		background: color-mix(in srgb, var(--warning-color) 14%, transparent);
		color: var(--rb-ink-warning);
		font-size: 11px;
		font-weight: 500;
	}
	.rb-recovery-text {
		@include dc.line;
	}
	.rb-recovery-after .rb-recovery-text {
		@include dc.note;
	}
	.rb-recovery-note {
		@include dc.note;
		font-weight: 600;
		color: var(--rb-fg);
	}
	.rb-recovery-check {
		@include dc.line;
		&.tone-warning { color: var(--rb-ink-warning); }
		&.tone-error { color: var(--rb-ink-error); }
	}
}
.rb-recovery-notif {
	margin: 0;
}
</style>
