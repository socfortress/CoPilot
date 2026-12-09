<template>
	<article class="rb-qp" tabindex="-1" :data-test="`queue-prompt-${item.node_id}`" :aria-label="`Prompt, run ${visibleText(item.run_id)}`">
		<header class="rb-qp-head">
			<div class="rb-qp-title">
				<span class="rb-qp-kind">Prompt</span>
				<span v-if="item.node_name" class="rb-qp-name"><Breakable :text="item.node_name" mono /></span>
				<span v-if="item.self_requested" class="rb-qp-tag tone-warning" data-test="prompt-self">requested by you</span>
				<span v-if="item.simulated" class="rb-qp-tag tone-sim">Simulated run</span>
				<span v-if="item.needs_resume" class="rb-qp-tag tone-warning" data-test="prompt-needs-resume">Needs resume</span>
			</div>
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
						{{ since.local }}<template v-if="age"> · <span data-test="prompt-age">{{ age }}</span></template><template v-if="expires && !item.past_window"> · <span data-test="prompt-expires">{{ expires }}</span></template>
					</dd>
				</div>
			</dl>
		</header>

		<div class="rb-qp-body">
			<p class="rb-qp-question" data-test="prompt-question">
				<Icon name="carbon:help" :size="14" />
				<span>{{ visibleText(item.question) }}</span>
			</p>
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
			<div v-if="item.options.length" class="rb-qp-actions">
				<n-button
					v-for="(opt, i) in item.options"
					:key="`${i}:${opt}`"
					size="small"
					type="primary"
					data-test="prompt-option"
					:loading="isAnswering(opt)"
					:disabled="!!deciding || !view.answerable"
					@click="approvalsQueue.answer(item, opt)"
				>
					{{ visibleText(opt) }}
				</n-button>
			</div>
			<p v-else class="rb-qp-locked" data-test="prompt-no-options">{{ PROMPT_NO_OPTIONS }}</p>
			<!-- PB-5: an interrupted run's prompt past its window: resuming the run expires it at once -->
			<p v-if="item.past_window" class="rb-qp-locked" role="status" data-test="prompt-past-window">{{ PROMPT_PAST_WINDOW_TEXT }}</p>
			<p v-if="view.lockText" class="rb-qp-locked" data-test="prompt-locked">
				{{ view.lockText }}
				<template v-if="item.needs_resume">{{ PROMPT_RESUME_HINT }}</template>
			</p>
		</div>

		<footer class="rb-qp-foot">
			<n-button size="small" secondary data-test="prompt-open-run" @click="openRun(item.run_id)">
				<template #icon><Icon name="carbon:flow" :size="14" /></template>
				Open run
			</n-button>
			<span class="rb-qp-run">Run <code>{{ visibleText(item.run_id) }}</code></span>
		</footer>
	</article>
</template>

<script setup lang="ts">
// RB-9D: one open prompt in the approvals queue: who launched the run, for which playbook, alert and customer, the
// question (as text, with the approval card's fetched-data warning when it echoes a bound value) and its options as
// buttons. An option answers through the respond route the run page uses (approvalsQueue.answer, bound to this
// prompt's run), with RB-6D's rules (promptQueueView): a changed endpoint mode disables the options with its notice, an
// interrupted run says to resume it, a prompt the caller may not answer says who may, and (RB-29D) an answer the server
// couldn't save shows its message with the options still enabled. Every value is text.
import type { PlaybookApprovalScope, PlaybookPromptItem } from "@/types/playbooks.d"
import { NButton } from "naive-ui"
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
.rb-qp {
	padding: 12px 14px;
	border: 1px solid var(--rb-line);
	border-radius: 10px;
	background: var(--rb-surface);
	box-shadow: var(--rb-card-shadow);
	overflow-wrap: anywhere;
	min-width: 0;
	&:focus {
		outline: none;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
.rb-qp-head {
	display: flex;
	flex-direction: column;
	gap: 6px;
}
.rb-qp-title {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 8px;
	min-width: 0;
	.rb-qp-kind {
		font-size: 13px;
		font-weight: 700;
		color: var(--rb-fg);
	}
	.rb-qp-name {
		font-size: 12px;
		color: var(--rb-fg-2);
		min-width: 0;
	}
}
.rb-qp-tag {
	display: inline-flex;
	align-items: center;
	padding: 1px 8px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	&.tone-warning {
		color: var(--rb-ink-warning);
		background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	}
	&.tone-sim {
		color: var(--rb-ink-info);
		background: color-mix(in srgb, var(--info-color) 14%, transparent);
	}
}
.rb-qp-meta {
	display: flex;
	flex-wrap: wrap;
	gap: 4px 16px;
	margin: 0;
	font-size: 12px;
	> div {
		display: flex;
		gap: 5px;
		min-width: 0;
	}
	dt {
		color: var(--rb-fg-2);
	}
	dd {
		margin: 0;
		min-width: 0;
		color: var(--rb-fg);
		overflow-wrap: anywhere;
	}
}
.rb-qp-body {
	margin: 10px 0 0;
	padding: 10px 11px;
	border: 1px solid var(--warning-color);
	border-radius: 8px;
	background: color-mix(in srgb, var(--warning-color) 7%, transparent);
	min-width: 0;
}
.rb-qp-question {
	display: flex;
	align-items: flex-start;
	gap: 6px;
	margin: 0 0 8px;
	min-width: 0;
	font-size: 12px;
	font-weight: 700;
	line-height: 1.45;
	color: var(--rb-ink-warning);
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	> :first-child {
		flex-shrink: 0;
		margin-top: 1px;
	}
	span {
		min-width: 0;
	}
}
.rb-qp-actions {
	display: flex;
	flex-wrap: wrap;
	gap: 8px;
}
.rb-qp-notice {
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
.rb-qp-notice-title {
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
.rb-qp-notice-msg {
	margin: 0 0 4px;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.rb-qp-unsaved-msg {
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
.rb-qp-locked {
	margin: 8px 0 0;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-qp-foot {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px 12px;
	margin-top: 10px;
	.rb-qp-run {
		font-size: 11.5px;
		color: var(--rb-fg-2);
		min-width: 0;
		overflow-wrap: anywhere;
		code {
			font-family: var(--rb-mono);
		}
	}
}
</style>
