<template>
	<article class="rbc-card rb-qi" tabindex="-1" :data-test="`queue-item-${item.node_id}`" :aria-label="`${action}, run ${visibleText(item.run_id)}`">
		<!-- the run page's own card stack (NodeCards: SH4's Shuffle target, the exact inputs as launched, the approval
		     gate), flat: this item is the card. Its header and record go in the gate's head, which hands the countdown. -->
		<NodeCards :node-id="item.node_id" :result="run" risk="change" :untrusted :prompt="null" flat>
			<template #head="{ expiry }">
				<header class="rb-qi-head">
					<span class="rbc-tile rbc-cat-change"><Icon name="carbon:locked" :size="15" /></span>
					<div class="rb-qi-title">
						<span class="rbc-lb">Approval</span>
						<span class="rb-qi-action">
							{{ action }}<template v-if="hostName"> · <Breakable :text="hostName" /></template>
						</span>
					</div>
					<span
						v-if="expiry"
						class="rbc-tag rb-approval-expiry"
						:class="expiry.expired ? 'expired' : 'rbc-tag--warn'"
						:title="expiry.at ?? undefined"
					>
						<Icon name="carbon:time" :size="12" />
						{{ expiry.text }}
					</span>
				</header>
				<div v-if="item.self_requested || item.simulated" class="rb-qi-tags">
					<span v-if="item.self_requested" class="rbc-tag rbc-tag--warn" data-test="queue-self">requested by you</span>
					<span v-if="item.simulated" class="rbc-tag rbc-tag--info">Simulated run</span>
				</div>
				<div class="rbc-sep" />
				<dl class="rb-qi-meta">
					<div>
						<dt>Playbook</dt>
						<dd>{{ item.playbook_name ? visibleText(item.playbook_name) : "Unsaved playbook" }}</dd>
					</div>
					<div v-if="item.node_name">
						<dt>Block</dt>
						<dd class="rb-qi-name"><Breakable :text="item.node_name" mono /></dd>
					</div>
					<div v-if="item.alert_id != null">
						<dt>Alert</dt>
						<dd><AlertLink :alert-id="item.alert_id">#{{ item.alert_id }}</AlertLink></dd>
					</div>
					<div>
						<dt>Customer</dt>
						<dd>{{ item.customer_code ? visibleText(item.customer_code) : NOT_RECORDED }}</dd>
					</div>
					<div>
						<dt>Requested by</dt>
						<dd>{{ item.requested_by ? visibleText(item.requested_by) : NOT_RECORDED }}</dd>
					</div>
					<div v-if="since">
						<dt>Waiting since</dt>
						<dd :title="since.utc">{{ since.local }}</dd>
					</div>
					<div class="rb-qi-run">
						<dt>Run</dt>
						<dd><code>{{ visibleText(item.run_id) }}</code></dd>
					</div>
				</dl>
				<div class="rbc-sep" />
				<!-- the host the change acts on, as the server recorded it (a Shuffle change shows SH4's own target below) -->
				<div v-if="host" class="rbc-fld rb-qi-target" role="group" aria-label="Target (as recorded)" data-test="queue-host">
					<span class="rbc-lb">Target, as recorded</span>
					<div class="rbc-inp rbc-inp--v rb-qi-host">
						<Icon name="carbon:laptop" :size="14" class="rbc-mu3" />
						<span class="rbc-mono rbc-t12">{{ visibleText(host.hostname) }}</span>
					</div>
					<dl class="rb-qi-meta">
						<div>
							<dt>{{ host.labels.customer }}</dt>
							<dd>{{ visibleText(host.customer) }}</dd>
						</div>
						<div>
							<dt>{{ host.labels.os }}</dt>
							<dd>{{ visibleText(host.os) }}</dd>
						</div>
						<div v-if="host.critical">
							<dt>{{ host.labels.critical }}</dt>
							<!-- SBD-10: with mode_changed the card offers no Approve, so the line doesn't describe one -->
							<dd class="critical" data-test="queue-critical">{{ item.mode_changed ? CRITICAL_ASSET : CRITICAL_ASSET_APPROVE }}</dd>
						</div>
					</dl>
				</div>
			</template>
			<template #actions-end>
				<DecisionButton tone="q" icon="carbon:arrow-right" class="rb-qi-open" @click="openRun(item.run_id)">Open run</DecisionButton>
			</template>
		</NodeCards>
	</article>
</template>

<script setup lang="ts">
// One approval in the queue (D38): who asked, for which playbook, alert and customer, the recorded target, and the
// run page's own cards (NodeCards: SH4's Shuffle target, the inputs as launched, ApprovalCard with its countdown and
// refusal notices). The card decides through a decider bound to THIS item's run (approvalDecider.ts), so Approve,
// Deny and Withdraw use the existing routes with every refusal. Every server value is text (visibleText).
// Drawn as the board's card (A6): a category tile, "Approval", the action and its host, the countdown as a tag; the
// record as label / value rows; the target as recorded in a filled field; what Approve runs; then Approve, Deny,
// Withdraw and, at the right, Open run.
import type { PlaybookApprovalItem, PlaybookApprovalScope } from "@/types/playbooks.d"
import { computed, provide } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import AlertLink from "./AlertLink.vue"
import { ApprovalDeciderKey } from "./approvalDecider"
import { actionLabel, CRITICAL_ASSET, CRITICAL_ASSET_APPROVE, hostTarget, toNodeRun, untrustedRows } from "./approvalsQueue"
import { clockText } from "./blockView"
import Breakable from "./Breakable.vue"
import DecisionButton from "./DecisionButton.vue"
import NodeCards from "./NodeCards.vue"
import { NOT_RECORDED } from "./shuffle"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	item: PlaybookApprovalItem
	scope: PlaybookApprovalScope
	receivedAt: number
}>()

const { approvalsQueue, typeLabels, openRun, runViewable } = useBuilderContext()

// the card stack below decides for this item's own run, never the run open in the editor; RB-14: a host lock's
// "Open that run" opens the holder through the builder's own run view (openRun), once runViewable says it may
provide(ApprovalDeciderKey, {
	...approvalsQueue.deciderFor(() => props.item, props.scope),
	openRun,
	runViewable,
	runId: computed(() => props.item.run_id ?? null)
})

const action = computed(() => actionLabel(props.item, typeLabels.value))
const run = computed(() => toNodeRun(props.item, props.receivedAt))
const untrusted = computed(() => untrustedRows(props.item))
const host = computed(() => hostTarget(props.item))
// the host in the title, only when the record names one ("Quarantine host · dc01")
const hostName = computed(() => (host.value && host.value.hostname !== NOT_RECORDED ? host.value.hostname : ""))
const since = computed(() => (props.item.awaiting_since ? clockText(props.item.awaiting_since) : null))
</script>

<style scoped lang="scss">
.rb-qi {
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
}
.rb-qi-head {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 6px 8px;
	min-width: 0;
}
.rb-qi-title {
	display: flex;
	flex-direction: column;
	gap: 2px;
	flex: 1 1 140px;
	min-width: 0;
	.rb-qi-action {
		font-size: 14px;
		font-weight: 600;
		line-height: 1.3;
		color: var(--rb-fg);
	}
}
.rb-approval-expiry {
	font-variant-numeric: tabular-nums;
	white-space: nowrap; /* rb-nowrap: a short countdown ("expires in 23 h") */
}
.rb-qi-tags {
	display: flex;
	flex-wrap: wrap;
	gap: 6px;
}
// the record: a 104px label, the value at the right, wrapping
.rb-qi-meta {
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
		overflow-wrap: anywhere;
	}
	dd {
		flex: 1 1 0;
		min-width: 0;
		margin: 0;
		text-align: right;
		color: var(--rb-fg);
		white-space: pre-wrap;
		overflow-wrap: anywhere;
		&.critical {
			font-weight: 600;
			color: var(--rb-ink-error);
		}
	}
	code {
		padding: 0;
		background: none;
		font-family: var(--rb-mono);
		font-size: 11px;
	}
}
// at the right of the actions (on a line of its own, still at the right, when they don't fit beside it)
.rb-qi-open {
	margin-left: auto;
}
.rb-qi-host {
	align-items: flex-start;
	> :first-child {
		flex: none;
		margin-top: 3px;
	}
	span {
		min-width: 0;
		overflow-wrap: anywhere;
		line-height: 1.6;
	}
}
</style>
