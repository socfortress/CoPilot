<template>
	<!-- the approval gate for a pending change action, and an approved one running (D28, D29), with what it runs:
	     under a block's row behind the card's Details, in the approvals queue (`flat`) in view above the actions -->
	<ApprovalCard
		v-if="result.status === 'awaiting_approval' || result.status === 'running'"
		:node-id
		:result
		:risk
		:untrusted
		:label
		:flat
	>
		<template v-if="$slots.head" #head="head"><slot name="head" v-bind="head" /></template>
		<template v-if="shuffleTarget || datastoreTarget || launched" #details>
			<!-- SH4: a queued Shuffle change: what it runs in Shuffle, from the run's record (app, action, risk, hints,
			     credential, runner, or a workflow's steps), above the exact arguments below -->
			<ShuffleApprovalTarget v-if="shuffleTarget" :view="shuffleTarget" class="rb-launched-target" />
			<!-- SB-5: a queued Shuffle datastore delete: the entry it deletes, from the run's record (key, category, a
			     preview of the stored value, its size, when it was edited, the organization's reference) -->
			<ShuffleDatastoreTarget v-if="datastoreTarget" :view="datastoreTarget" class="rb-launched-target" />
			<!-- why whoever built or launched it wants this quarantine: words for the approver, apart from what Approve runs -->
			<div v-if="reason !== null" class="rb-why" role="group" aria-label="Reason" data-test="approval-reason">
				<span class="rb-why-head">Reason</span>
				<p v-if="reason" class="rb-why-text">{{ visibleText(reason) }}</p>
				<p v-else class="rb-why-none">None given.</p>
			</div>
			<!-- what Approve runs: the inputs the run recorded for this change (never the canvas bindings, editable after
			     launch), every key and value whole, as text -->
			<div v-if="launched" class="rb-launched" role="group" :aria-label="launchedTitle">
				<div class="rb-launched-head">
					<Icon name="carbon:locked" :size="12" />
					<span>{{ launchedTitle }}</span>
				</div>
				<p v-if="!launchedRows.length" class="rb-launched-none">No inputs were recorded for this action.</p>
				<dl v-else class="rb-launched-list">
					<template v-for="row in launchedRows" :key="row.key">
						<dt><Breakable :text="row.key" mono /></dt>
						<dd>{{ visibleText(row.value) }}</dd>
					</template>
				</dl>
			</div>
		</template>
		<template v-if="$slots['actions-end']" #actions-end><slot name="actions-end" /></template>
	</ApprovalCard>

	<!-- D34: an interrupted block (R18): may it have run, and Re-run / Skip as the server offers them. SB-3: an error
	     that may have run, for Check in Shuffle (the card itself shows only when the server offers it) -->
	<RecoveryCard v-if="result.status === 'interrupted' || result.status === 'error'" :node-id :result :risk :label />

	<!-- prompt: ask the analyst a question mid-flow -->
	<div v-if="result.status === 'awaiting_prompt' && prompt" class="rb-prompt">
		<div class="rb-prompt-main">
			<div class="rb-prompt-text">
				<div class="rb-prompt-head">
					<span class="rb-prompt-glyph" role="img" aria-label="Waiting for an answer" title="Waiting for an answer">
						<Icon name="carbon:help" :size="15" />
					</span>
					<span class="rb-prompt-title">
						<Breakable v-if="label" :text="label" />
						<template v-else>Waiting for an answer</template>
					</span>
					<!-- PB-5: how long it has left (a prompt nobody answers in time expires) -->
					<span
						v-if="promptExpires && !result.prompt_past_window"
						class="rb-prompt-expiry"
						data-test="prompt-expires"
						:title="promptExpiresAt ?? undefined"
					>
						{{ promptExpires }}
					</span>
				</div>
				<p class="rb-prompt-question">{{ visibleText(prompt.question) }}</p>
			</div>

			<div v-if="result.prompt_past_window || promptTaint.length || promptView.modeNotice || promptView.errorText" class="rb-prompt-warn">
				<!-- PB-5: an interrupted run's prompt past its window: a resume would expire it at once -->
				<p v-if="result.prompt_past_window" class="rb-prompt-past" role="status" data-test="prompt-past-window">
					{{ PROMPT_PAST_WINDOW_TEXT }}
				</p>
				<!-- RB-39D: the question echoes fetched data: where it came from, as the approvals queue says it -->
				<UntrustedInputsNote v-if="promptTaint.length" :rows="promptTaint" :title="PROMPT_TAINT_TITLE" :lead="PROMPT_TAINT_LEAD" />
				<!-- RB-6: the run was launched under another endpoint mode than the backend's now (the run read says so, or an
				     answer was refused 409 mode_changed): no answer is taken, as on an approval card; cancelling the run closes it -->
				<div
					v-if="promptView.modeNotice"
					class="rb-prompt-notice"
					:role="promptView.modeNotice.refused ? 'alert' : 'status'"
					data-test="prompt-mode-changed"
				>
					<p class="rb-prompt-notice-title">
						<Icon name="carbon:warning-alt-filled" :size="12" />
						<span>{{ promptView.modeNotice.title }}</span>
					</p>
					<p class="rb-prompt-notice-msg">{{ visibleText(promptView.modeNotice.message) }}</p>
					<p class="rb-prompt-notice-msg" data-test="prompt-close-hint">{{ promptView.modeNotice.hint }}</p>
					<!-- the prompt's only way out: cancelling the run, offered here only when the server says this caller may
					     (can_cancel), through the builder's own confirmation -->
					<DecisionButton
						v-if="promptView.modeNotice.cancel && canCancel"
						small
						tone="err"
						icon="carbon:close-outline"
						class="rb-prompt-cancel"
						data-test="prompt-cancel-run"
						:disabled="!!deciding"
						@click="cancelRun"
					>
						Cancel run
					</DecisionButton>
				</div>
				<!-- RB-29D: the last answer wasn't saved (503): the server's own message; the options stay enabled to answer again -->
				<div v-if="promptView.errorText" class="rb-prompt-notice" role="alert" data-test="prompt-unsaved">
					<p class="rb-prompt-notice-msg rb-prompt-unsaved-msg">
						<Icon name="carbon:warning-alt-filled" :size="12" />
						<span>{{ visibleText(promptView.errorText) }}</span>
					</p>
				</div>
			</div>

			<!-- the answers, as small buttons -->
			<div class="rb-prompt-actions">
				<DecisionButton
					v-for="(opt, i) in prompt.options"
					:key="`${i}:${opt}`"
					small
					:loading="!!deciding && deciding.kind === 'respond' && deciding.nodeId === nodeId && deciding.option === opt"
					:disabled="!!deciding || !promptView.answerable"
					@click="respondPrompt(nodeId, opt)"
				>
					{{ visibleText(opt) }}
				</DecisionButton>
			</div>

			<div v-if="promptView.lockText || promptSince" class="rb-prompt-after">
				<!-- RB-5: a finished, failed, cancelled or interrupted run answers no prompt: the server's own reason -->
				<p v-if="promptView.lockText" class="rb-prompt-locked" data-test="prompt-locked">{{ promptView.lockText }}</p>
				<!-- PB-5: when it began waiting and for how long, behind Details (closed in a pane, open in a wide step) -->
				<div v-if="promptSince" class="rb-prompt-details" :class="{ 'is-open': promptDetailsOpen }">
					<button
						type="button"
						class="rbc-link rb-prompt-details-toggle"
						:aria-expanded="promptDetailsOpen ? 'true' : 'false'"
						:aria-controls="promptDetailsId"
						data-test="prompt-details-toggle"
						@click="promptDetailsOpen = !promptDetailsOpen"
					>
						<Icon :name="promptDetailsOpen ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="12" />
						Details
					</button>
					<div :id="promptDetailsId" class="rb-prompt-details-body">
						<p class="rb-prompt-since" data-test="prompt-since">
							Waiting since <span :title="promptSince.utc">{{ promptSince.local }}</span><template v-if="promptAge"> · {{ promptAge }}</template>
						</p>
					</div>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
// One block's decision cards (D24): the approval card and the prompt card, shared by the block's own inspector
// (BlockConfig) and a sub-playbook block's inner list (SubplaybookInner), so an inner decision is taken through the
// very same card, capability gating and refusal handling as a top-level one. Every decision is keyed by `nodeId`
// (an inner id such as `sub/ask` included); the API wrapper percent-encodes it.
// Each is the run's decision card (decisionCard.scss): a first line with the block's name (`label`) and the time
// left, one line of what is waited for (a prompt: its question), then the small actions (a prompt: its answers).
// `flat` and the `head` / `actions-end` slots are the approvals queue's item, passed on to ApprovalCard.
import type { UntrustedSourceRow } from "./blockNames"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { runModeChanged } from "./approvalCard"
import ApprovalCard from "./ApprovalCard.vue"
import { PROMPT_TAINT_LEAD, PROMPT_TAINT_TITLE, promptQuestionTaint } from "./approvalsQueue"
import { clockText, isoMs, launchedInputs } from "./blockView"
import Breakable from "./Breakable.vue"
import DecisionButton from "./DecisionButton.vue"
import { promptCardView } from "./promptCard"
import { PROMPT_PAST_WINDOW_TEXT, promptDeadlineMs, promptExpiryText, waitedText } from "./promptExpiry"
import RecoveryCard from "./RecoveryCard.vue"
import { isShuffleDatastoreType, isShuffleType, shuffleDatastoreView, shuffleSnapshotView } from "./shuffle"
import ShuffleApprovalTarget from "./ShuffleApprovalTarget.vue"
import ShuffleDatastoreTarget from "./ShuffleDatastoreTarget.vue"
import UntrustedInputsNote from "./UntrustedInputsNote.vue"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	nodeId: string
	result: PlaybookNodeRun
	risk?: string | null
	untrusted: UntrustedSourceRow[]
	prompt: { question: string; options: string[] } | null
	/** The block's name, in a card's first line. */
	label?: string | null
	/** The approvals queue's item (ApprovalCard's `flat`). */
	flat?: boolean
}>()

defineSlots<{
	head?: (props: { expiry: { expired: boolean; text: string; at: string | null } | null; ended: boolean }) => unknown
	"actions-end"?: () => unknown
}>()

const ctx = useBuilderContext()
const { deciding, respondPrompt } = ctx

// RB-5 / RB-6: whether the prompt's options can be answered now, from the run's status and its endpoint mode (read
// defensively: an older backend, or a stub context, has neither, and the server then decides)
// RB-6: whether the server lets this caller cancel the open run (R17 can_cancel), the prompt's only way out once its
// mode changed; unknown (a partial context) reads as null, and the card then shows the hint without a button
const canCancel = computed<boolean | null>(() => {
	const v = ctx.canCancelRun?.value
	return typeof v === "boolean" ? v : null
})
const promptView = computed(() =>
	promptCardView({
		runStatus: ctx.runStatus?.value?.status ?? null,
		modeChanged: runModeChanged(ctx.runStatus?.value),
		notice: ctx.approvalNotice?.(props.nodeId) ?? null,
		canCancel: canCancel.value
	})
)
function cancelRun() {
	ctx.cancelRun?.()
}

// RB-39D: an awaiting prompt whose question carries fetched data says so, with the queue's own rows and words
// (the run's block names, inner sub-playbook blocks included, name a source the server gave by id only)
const promptTaint = computed(() => promptQuestionTaint(props.result, ctx.runLabels?.value ?? {}))

// the prompt's Details (when it began waiting): closed until opened; a wide card shows it anyway
const promptDetailsOpen = ref(false)
const promptDetailsId = `rb-prompt-details-${useId()}`

// PB-5: an open prompt's "Waiting since" and how long it has waited, the age refreshed every minute
const now = ref(Date.now())
let ageTimer: ReturnType<typeof setInterval> | null = null
const promptSince = computed(() => (props.result.awaiting_since ? clockText(props.result.awaiting_since) : null))
const promptAge = computed(() => waitedText(isoMs(props.result.awaiting_since), now.value))
// PB-5: when it expires, by the server's clock (its seconds left anchored at the read they came with)
const promptDeadline = computed(() =>
	promptDeadlineMs(props.result.prompt_expires_in_seconds, props.result.prompt_expires_at, props.result.received_at ?? Number.NaN)
)
const promptExpires = computed(() => (props.result.status === "awaiting_prompt" ? promptExpiryText(promptDeadline.value, now.value) : ""))
const promptExpiresAt = computed(() => (props.result.prompt_expires_at ? (clockText(props.result.prompt_expires_at)?.local ?? null) : null))
// Once past its deadline the server settles the prompt 'expired' on the next read: ask for that read once (never on an
// interrupted run's prompt, which a read doesn't expire)
watch(
	() =>
		props.result.status === "awaiting_prompt" && !props.result.prompt_past_window && Number.isFinite(promptDeadline.value) && now.value >= promptDeadline.value
			? promptDeadline.value
			: null,
	d => {
		if (d != null) ctx.onApprovalExpired?.(props.nodeId, d)
	},
	{ immediate: true }
)
onMounted(() => {
	ageTimer = setInterval(() => {
		now.value = Date.now()
	}, 60_000)
})
onBeforeUnmount(() => {
	if (ageTimer !== null) clearInterval(ageTimer)
	ageTimer = null
})

// The recorded `pending_inputs` of a change awaiting approval (or approved and running): the host, action, command
// or parameters Approve runs. An inner change's card (D24) has no canvas card of its own to show them on.
const launched = computed(() => launchedInputs(props.result))
/** A quarantine's reason as the run recorded it: "" when none was given, null for any other block. */
const reason = computed(() => (launched.value && props.result.node_type === "velociraptor_quarantine" ? (launched.value.reason ?? "").trim() : null))
const launchedRows = computed(() =>
	Object.entries(launched.value ?? {})
		.filter(([key]) => reason.value === null || key !== "reason")
		.map(([key, value]) => ({ key, value }))
)
// SH4: a Shuffle change's recorded snapshot, read only on a Shuffle block (any other block, an endpoint change
// included, never shows a Shuffle target, whatever its record carries)
const shuffleTarget = computed(() => (isShuffleType(props.result.node_type) ? shuffleSnapshotView(props.result) : null))
// SB-5: a datastore delete's recorded entry, read only on a datastore block
const datastoreTarget = computed(() => (isShuffleDatastoreType(props.result.node_type) ? shuffleDatastoreView(props.result) : null))
const launchedTitle = computed(() =>
	props.result.status === "awaiting_approval" ? "Inputs as launched: what Approve runs" : "Inputs as launched"
)
</script>

<style scoped lang="scss">
@use "./decisionCard" as dc;

// a quarantine's reason, above what Approve runs
.rb-why {
	display: flex;
	flex-direction: column;
	gap: 4px;
	min-width: 0;
	margin-bottom: 4px;
	.rb-why-head {
		font-size: 11px;
		font-weight: 600;
		line-height: 1.3;
		color: var(--rb-fg-2);
	}
	.rb-why-text {
		margin: 0;
		font-size: 12px;
		line-height: 1.45;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}
	.rb-why-none {
		@include dc.note;
	}
}
// what Approve runs (ApprovalCard's details): the recorded inputs, every key and value whole
.rb-launched {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
	margin: 0;
	.rb-launched-head {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		min-width: 0;
		overflow-wrap: anywhere;
		font-size: 11px;
		font-weight: 600;
		line-height: 1.3;
		letter-spacing: 0.01em;
		color: var(--rb-fg-2);
		> :first-child {
			flex: none;
			margin-top: 1px;
		}
	}
	.rb-launched-none {
		@include dc.note;
	}
	.rb-launched-list {
		@include dc.record;
	}
}
.rb-launched-target {
	margin: 0;
}
.rb-prompt {
	@include dc.card;
	.rb-prompt-main {
		@include dc.main;
	}
	.rb-prompt-text {
		@include dc.text;
	}
	.rb-prompt-warn {
		@include dc.warn;
	}
	.rb-prompt-actions {
		@include dc.actions;
	}
	.rb-prompt-after {
		@include dc.after;
	}
	.rb-prompt-head {
		@include dc.head;
	}
	.rb-prompt-glyph {
		@include dc.glyph;
	}
	.rb-prompt-title {
		@include dc.title;
	}
	.rb-prompt-expiry {
		@include dc.meta;
		white-space: nowrap; /* rb-nowrap: a short countdown ("expires in 23 h") */
	}
	.rb-prompt-question {
		@include dc.line;
		white-space: pre-wrap;
	}
	.rb-prompt-since,
	.rb-prompt-locked {
		@include dc.note;
	}
	.rb-prompt-past {
		@include dc.line;
		color: var(--rb-ink-warning);
	}
	.rb-prompt-notice {
		@include dc.notice;
		--rb-dc-nk: var(--error-color);
		--rb-dc-nki: var(--rb-ink-error);
	}
	.rb-prompt-notice-title {
		@include dc.notice-title;
		overflow-wrap: anywhere;
	}
	.rb-prompt-notice-msg {
		margin: 0;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}
	.rb-prompt-unsaved-msg {
		display: flex;
		align-items: flex-start;
		gap: 5px;
		color: var(--rb-ink-error);
		> :first-child {
			flex-shrink: 0;
			margin-top: 2px;
		}
	}
	.rb-prompt-cancel {
		align-self: flex-start;
	}
	.rb-prompt-details {
		@include dc.details(".rb-prompt-details-toggle", ".rb-prompt-details-body");
	}
	// the fetched-data note is a card of its own: the card's gap spaces it
	:deep(.rb-untrusted-note) {
		margin: 0;
	}
}
</style>
