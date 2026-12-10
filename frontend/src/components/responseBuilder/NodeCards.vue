<template>
	<!-- SH4: a queued Shuffle change: what it runs in Shuffle, from the run's record (app, action, risk, hints,
	     credential, runner, or a workflow's steps), above the exact arguments below -->
	<ShuffleApprovalTarget
		v-if="shuffleTarget && (result.status === 'awaiting_approval' || result.status === 'running')"
		:view="shuffleTarget"
	/>
	<!-- SB-5: a queued Shuffle datastore delete: the entry it deletes, from the run's record (key, category, a preview
	     of the stored value, its size, when it was edited, the organization's reference) -->
	<ShuffleDatastoreTarget
		v-if="datastoreTarget && (result.status === 'awaiting_approval' || result.status === 'running')"
		:view="datastoreTarget"
	/>

	<!-- what Approve runs: the inputs the run recorded for this change (never the canvas bindings, editable after
	     launch), every key and value whole, as text, above the buttons that act on them -->
	<div
		v-if="launched && (result.status === 'awaiting_approval' || result.status === 'running')"
		class="rb-launched"
		role="group"
		:aria-label="launchedTitle"
	>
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

	<!-- the approval gate for a pending change action, and an approved one running (D28, D29) -->
	<ApprovalCard
		v-if="result.status === 'awaiting_approval' || result.status === 'running'"
		:node-id
		:result
		:risk
		:untrusted
	/>

	<!-- D34: an interrupted block (R18): may it have run, and Re-run / Skip as the server offers them. SB-3: an error
	     that may have run, for Check in Shuffle (the card itself shows only when the server offers it) -->
	<RecoveryCard v-if="result.status === 'interrupted' || result.status === 'error'" :node-id :result :risk />

	<!-- prompt: ask the analyst a question mid-flow -->
	<div v-if="result.status === 'awaiting_prompt' && prompt" class="rb-prompt">
		<div class="rb-prompt-head">
			<Icon name="carbon:help" :size="14" />
			<span>{{ visibleText(prompt.question) }}</span>
		</div>
		<!-- PB-5: when it began waiting and for how long (a prompt nobody answers in time expires) -->
		<p v-if="promptSince" class="rb-prompt-since" data-test="prompt-since">
			Waiting since <span :title="promptSince.utc">{{ promptSince.local }}</span><template v-if="promptAge"> · {{ promptAge }}</template><template v-if="promptExpires && !result.prompt_past_window"> · <span data-test="prompt-expires" :title="promptExpiresAt ?? undefined">{{ promptExpires }}</span></template>
		</p>
		<!-- PB-5: an interrupted run's prompt past its window: a resume would expire it at once -->
		<p v-if="result.prompt_past_window" class="rb-prompt-since rb-prompt-past" role="status" data-test="prompt-past-window">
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
			<n-button
				v-if="promptView.modeNotice.cancel && canCancel"
				size="tiny"
				secondary
				class="rb-prompt-cancel"
				data-test="prompt-cancel-run"
				:disabled="!!deciding"
				@click="cancelRun"
			>
				<template #icon><Icon name="carbon:close-outline" :size="12" /></template>
				Cancel run
			</n-button>
		</div>
		<!-- RB-29D: the last answer wasn't saved (503): the server's own message; the options stay enabled to answer again -->
		<div v-if="promptView.errorText" class="rb-prompt-notice" role="alert" data-test="prompt-unsaved">
			<p class="rb-prompt-notice-msg rb-prompt-unsaved-msg">
				<Icon name="carbon:warning-alt-filled" :size="12" />
				<span>{{ visibleText(promptView.errorText) }}</span>
			</p>
		</div>
		<div class="rb-prompt-actions">
			<n-button
				v-for="(opt, i) in prompt.options"
				:key="`${i}:${opt}`"
				size="small"
				type="primary"
				:loading="!!deciding && deciding.kind === 'respond' && deciding.nodeId === nodeId && deciding.option === opt"
				:disabled="!!deciding || !promptView.answerable"
				@click="respondPrompt(nodeId, opt)"
			>
				{{ visibleText(opt) }}
			</n-button>
		</div>
		<!-- RB-5: a finished, failed, cancelled or interrupted run answers no prompt: the server's own reason -->
		<p v-if="promptView.lockText" class="rb-prompt-locked" data-test="prompt-locked">{{ promptView.lockText }}</p>
	</div>
</template>

<script setup lang="ts">
// One block's decision cards (D24): the approval card and the prompt card, shared by the block's own inspector
// (BlockConfig) and a sub-playbook block's inner list (SubplaybookInner), so an inner decision is taken through the
// very same card, capability gating and refusal handling as a top-level one. Every decision is keyed by `nodeId`
// (an inner id such as `sub/ask` included); the API wrapper percent-encodes it.
import type { UntrustedSourceRow } from "./blockNames"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { NButton } from "naive-ui"
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { runModeChanged } from "./approvalCard"
import ApprovalCard from "./ApprovalCard.vue"
import { PROMPT_TAINT_LEAD, PROMPT_TAINT_TITLE, promptQuestionTaint } from "./approvalsQueue"
import { clockText, isoMs, launchedInputs } from "./blockView"
import Breakable from "./Breakable.vue"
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
const launchedRows = computed(() => Object.entries(launched.value ?? {}).map(([key, value]) => ({ key, value })))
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
.rb-launched {
	margin: 10px 0 0;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	background: var(--rb-surface);
	.rb-launched-head {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		min-width: 0;
		overflow-wrap: anywhere;
		font-size: 11.5px;
		font-weight: 600;
		color: var(--rb-ink-warning);
	}
	.rb-launched-none {
		margin: 4px 0 0;
		font-size: 11.5px;
		color: var(--rb-fg-2);
	}
	.rb-launched-list {
		display: grid;
		grid-template-columns: minmax(0, max-content) minmax(0, 1fr);
		gap: 3px 10px;
		margin: 6px 0 0;
		font-size: 12px;
		dt {
			min-width: 0;
			overflow-wrap: anywhere;
			color: var(--rb-fg-2);
		}
		dd {
			margin: 0;
			min-width: 0;
			font-family: var(--rb-mono);
			white-space: pre-wrap;
			overflow-wrap: anywhere;
			color: var(--rb-fg);
		}
	}
}
.rb-prompt {
	margin: 10px 0;
	padding: 10px 11px;
	border: 1px solid var(--warning-color);
	border-radius: 8px;
	background: color-mix(in srgb, var(--warning-color) 7%, transparent);
	.rb-prompt-head {
		display: flex;
		align-items: flex-start;
		gap: 6px;
		min-width: 0;
		overflow-wrap: anywhere;
		font-size: 12px;
		font-weight: 700;
		color: var(--rb-ink-warning);
		margin-bottom: 8px;
		line-height: 1.45;
	}
	.rb-prompt-since {
		margin: -4px 0 8px;
		font-size: 11.5px;
		line-height: 1.45;
		color: var(--rb-fg-2);
		overflow-wrap: anywhere;
	}
	.rb-prompt-past {
		margin-top: 0;
		color: var(--rb-ink-warning);
	}
	.rb-prompt-actions {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.rb-prompt-notice {
		margin: 0 0 9px;
		padding: 8px 9px;
		border-radius: 7px;
		border: 1px solid var(--error-color);
		background: color-mix(in srgb, var(--error-color) 8%, transparent);
		font-size: 11px;
		line-height: 1.45;
		color: var(--rb-fg);
		min-width: 0;
	}
	.rb-prompt-notice-title {
		display: flex;
		align-items: flex-start;
		gap: 5px;
		margin: 0 0 4px;
		font-weight: 700;
		color: var(--rb-ink-error);
		overflow-wrap: anywhere;
		> :first-child {
			flex-shrink: 0;
			margin-top: 2px;
		}
	}
	.rb-prompt-notice-msg {
		margin: 0 0 4px;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}
	.rb-prompt-unsaved-msg {
		display: flex;
		align-items: flex-start;
		gap: 5px;
		margin: 0;
		color: var(--rb-ink-error);
		> :first-child {
			flex-shrink: 0;
			margin-top: 2px;
		}
	}
	.rb-prompt-cancel {
		margin-top: 2px;
	}
	.rb-prompt-locked {
		margin: 8px 0 0;
		font-size: 11.5px;
		line-height: 1.45;
		color: var(--rb-fg-2);
		overflow-wrap: anywhere;
	}
}
</style>
