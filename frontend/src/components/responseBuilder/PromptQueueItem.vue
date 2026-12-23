<template>
	<article class="rbc-card rb-qp" tabindex="-1" :data-test="`queue-prompt-${item.node_id}`" :aria-label="`Prompt, run ${visibleText(item.run_id)}`">
		<header class="rb-qp-head">
			<span class="rbc-tile rbc-cat-prompt"><Icon name="carbon:help" :size="15" /></span>
			<div class="rb-qp-title">
				<span class="rbc-lb rb-qp-kind">Prompt</span>
				<span class="rb-qp-name">
					<Breakable v-if="item.node_name" :text="item.node_name" />
					<template v-else>Waiting for an answer</template>
				</span>
			</div>
			<!-- PB-5: how long it has left, by the server's clock as of the list's read -->
			<span v-if="expires && !item.past_window" class="rbc-tag rbc-tag--warn rb-qp-expiry" data-test="prompt-expires">
				<Icon name="carbon:time" :size="12" />
				{{ expires }}
			</span>
		</header>
		<div v-if="item.self_requested || item.simulated || item.needs_resume" class="rb-qp-tags">
			<span v-if="item.self_requested" class="rbc-tag rbc-tag--warn" data-test="prompt-self">requested by you</span>
			<span v-if="item.simulated" class="rbc-tag rbc-tag--info">Simulated run</span>
			<span v-if="item.needs_resume" class="rbc-tag rbc-tag--warn" data-test="prompt-needs-resume">Needs resume</span>
		</div>
		<div class="rbc-sep" />
		<dl class="rb-qp-meta">
			<div>
				<dt>Playbook</dt>
				<dd>{{ item.playbook_name ? visibleText(item.playbook_name) : "Unsaved playbook" }}</dd>
			</div>
			<div v-if="item.alert_id != null">
				<dt>Alert</dt>
				<dd><AlertLink :alert-id="item.alert_id">#{{ item.alert_id }}</AlertLink></dd>
			</div>
			<div>
				<dt>Customer</dt>
				<dd data-test="prompt-customer">{{ item.customer_code ? visibleText(item.customer_code) : NOT_RECORDED }}</dd>
			</div>
			<div>
				<dt>Requested by</dt>
				<dd>{{ item.requested_by ? visibleText(item.requested_by) : NOT_RECORDED }}</dd>
			</div>
			<div v-if="since">
				<dt>Waiting since</dt>
				<dd :title="since.utc">
					{{ since.local }}<template v-if="age"> · <span data-test="prompt-age">{{ age }}</span></template>
				</dd>
			</div>
			<div>
				<dt>Run</dt>
				<dd><code>{{ visibleText(item.run_id) }}</code></dd>
			</div>
		</dl>
		<div class="rbc-sep" />

		<div class="rbc-fld rb-qp-body">
			<span class="rbc-lb">Question</span>
			<p class="rb-qp-question" data-test="prompt-question">{{ visibleText(item.question) }}</p>
		</div>
		<!-- the question echoes fetched data: where it came from, as the approval card says it -->
		<UntrustedInputsNote v-if="taint.length" :rows="taint" :title="PROMPT_TAINT_TITLE" :lead="PROMPT_TAINT_LEAD" />
		<!-- RB-6: the endpoint mode changed since launch (the record says so, or an answer was refused): no answer is taken -->
		<div
			v-if="view.modeNotice"
			class="rb-qp-notice"
			:role="view.modeNotice.refused ? 'alert' : 'status'"
			data-test="prompt-mode-changed"
		>
			<p class="rb-qp-notice-title">
				<Icon name="carbon:warning-alt-filled" :size="12" />
				<span>{{ view.modeNotice.title }}</span>
			</p>
			<p class="rb-qp-notice-msg">{{ visibleText(view.modeNotice.message) }}</p>
			<p class="rb-qp-notice-msg">{{ view.modeNotice.hint }}</p>
		</div>
		<!-- RB-29D: the last answer wasn't saved (503): the server's own message; the options stay enabled to answer again -->
		<div v-if="view.errorText" class="rb-qp-notice" role="alert" data-test="prompt-unsaved">
			<p class="rb-qp-notice-msg rb-qp-unsaved-msg">
				<Icon name="carbon:warning-alt-filled" :size="12" />
				<span>{{ visibleText(view.errorText) }}</span>
			</p>
		</div>
		<p v-if="!item.options.length" class="rb-qp-locked" data-test="prompt-no-options">{{ PROMPT_NO_OPTIONS }}</p>
		<!-- the answers, then Open run at the right -->
		<div class="rb-qp-actions">
			<DecisionButton
				v-for="(opt, i) in item.options"
				:key="`${i}:${opt}`"
				data-test="prompt-option"
				:loading="isAnswering(opt)"
				:disabled="!!deciding || !view.answerable"
				@click="approvalsQueue.answer(item, opt)"
			>
				{{ visibleText(opt) }}
			</DecisionButton>
			<DecisionButton tone="q" icon="carbon:arrow-right" class="rb-qp-open" data-test="prompt-open-run" @click="openRun(item.run_id)">
				Open run
			</DecisionButton>
		</div>
		<!-- PB-5: an interrupted run's prompt past its window: resuming the run expires it at once -->
		<p v-if="item.past_window" class="rb-qp-locked" role="status" data-test="prompt-past-window">{{ PROMPT_PAST_WINDOW_TEXT }}</p>
		<p v-if="view.lockText" class="rb-qp-locked" data-test="prompt-locked">
			{{ view.lockText }}
			<template v-if="item.needs_resume">{{ PROMPT_RESUME_HINT }}</template>
		</p>
	</article>
</template>

<script setup lang="ts">
// RB-9D: one open prompt in the approvals queue: who launched the run, for which playbook, alert and customer, the
// question (as text, with the approval card's fetched-data warning when it echoes a bound value) and its options as
// buttons. An option answers through the respond route the run page uses (approvalsQueue.answer, bound to this
// prompt's run), with RB-6D's rules (promptQueueView): a changed endpoint mode disables the options with its notice, an
// interrupted run says to resume it, a prompt the caller may not answer says who may, and (RB-29D) an answer the server
// couldn't save shows its message with the options still enabled. Every value is text.
// Drawn as the approvals panel's card (board A6): a category tile, "Prompt", the block's name, the time left as a tag;
// the record as label / value rows; the question; then the answers and, at the right, Open run.
import type { PlaybookApprovalScope, PlaybookPromptItem } from "@/types/playbooks.d"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import AlertLink from "./AlertLink.vue"
import {
	PROMPT_NO_OPTIONS,
	PROMPT_RESUME_HINT,
	PROMPT_TAINT_LEAD,
	PROMPT_TAINT_TITLE,
	promptQueueView,
	untrustedRows
} from "./approvalsQueue"
import { clockText, isoMs } from "./blockView"
import Breakable from "./Breakable.vue"
import DecisionButton from "./DecisionButton.vue"
import { PROMPT_PAST_WINDOW_TEXT, promptDeadlineMs, promptExpiryText, waitedText } from "./promptExpiry"
import { NOT_RECORDED } from "./shuffle"
import UntrustedInputsNote from "./UntrustedInputsNote.vue"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	item: PlaybookPromptItem
	scope: PlaybookApprovalScope
	receivedAt: number
}>()

const { approvalsQueue, openRun } = useBuilderContext()
const deciding = approvalsQueue.deciding

const view = computed(() => promptQueueView(props.item, approvalsQueue.promptNotice(props.item)))
const taint = computed(() => untrustedRows(props.item))
const since = computed(() => (props.item.awaiting_since ? clockText(props.item.awaiting_since) : null))
// PB-5: how long it has waited, as of when the queue was read (a prompt expires after its answer window)
const age = computed(() => waitedText(isoMs(props.item.awaiting_since), props.receivedAt))
// PB-5: how long it has left, by the server's clock as of that read (the list is read again on its poll)
const expires = computed(() => promptExpiryText(promptDeadlineMs(props.item.expires_in_seconds, props.item.expires_at, props.receivedAt), props.receivedAt))

function isAnswering(opt: string): boolean {
	const d = deciding.value
	return !!d && d.kind === "respond" && d.runId === props.item.run_id && d.nodeId === props.item.node_id && d.option === opt
}
</script>

<style scoped lang="scss">
@use "./decisionCard" as dc;

.rb-qp {
	display: flex;
	flex-direction: column;
	gap: 10px;
	min-width: 0;
	padding: 12px;
	font-size: 13px;
	line-height: 1.35;
	overflow-wrap: anywhere;
	&:focus {
		outline: none;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
	// the fetched-data note is a card of its own: the item's gap spaces it
	:deep(.rb-untrusted-note) {
		margin: 0;
	}
}
.rb-qp-head {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 6px 8px;
	min-width: 0;
}
.rb-qp-title {
	display: flex;
	flex-direction: column;
	gap: 2px;
	flex: 1 1 140px;
	min-width: 0;
	.rb-qp-name {
		font-size: 14px;
		font-weight: 600;
		line-height: 1.3;
		color: var(--rb-fg);
	}
}
.rb-qp-expiry {
	font-variant-numeric: tabular-nums;
	white-space: nowrap; /* rb-nowrap: a short countdown ("expires in 23 h") */
}
.rb-qp-tags {
	display: flex;
	flex-wrap: wrap;
	gap: 6px;
}
// the record: a 104px label, the value at the right, wrapping
.rb-qp-meta {
	display: flex;
	flex-direction: column;
	margin: 0;
	> div {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 10px;
		min-height: 22px;
		min-width: 0;
		padding: 1px 0;
	}
	dt {
		flex: none;
		width: 104px;
		font-weight: 400;
		color: var(--rb-fg-2);
	}
	dd {
		flex: 1 1 0;
		min-width: 0;
		margin: 0;
		text-align: right;
		color: var(--rb-fg);
		overflow-wrap: anywhere;
	}
	code {
		padding: 0;
		background: none;
		font-family: var(--rb-mono);
		font-size: 11px;
	}
}
.rb-qp-question {
	margin: 0;
	min-width: 0;
	line-height: 1.45;
	color: var(--rb-fg);
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.rb-qp-actions {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
	min-width: 0;
}
// at the right of the answers (on a line of its own, still at the right, when they don't fit beside it)
.rb-qp-open {
	margin-left: auto;
}
.rb-qp-notice {
	@include dc.notice;
	--rb-dc-nk: var(--error-color);
	--rb-dc-nki: var(--rb-ink-error);
}
.rb-qp-notice-title {
	@include dc.notice-title;
	overflow-wrap: anywhere;
}
.rb-qp-notice-msg {
	margin: 0;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.rb-qp-unsaved-msg {
	display: flex;
	align-items: flex-start;
	gap: 5px;
	color: var(--rb-ink-error);
	> :first-child {
		flex-shrink: 0;
		margin-top: 2px;
	}
}
.rb-qp-locked {
	margin: 0;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
</style>
