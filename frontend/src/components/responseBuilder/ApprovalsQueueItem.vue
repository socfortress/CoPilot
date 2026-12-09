<template>
	<article class="rb-qi" tabindex="-1" :data-test="`queue-item-${item.node_id}`" :aria-label="`${action}, run ${visibleText(item.run_id)}`">
		<header class="rb-qi-head">
			<div class="rb-qi-title">
				<span class="rb-qi-action">{{ action }}</span>
				<span v-if="item.node_name" class="rb-qi-name"><Breakable :text="item.node_name" mono /></span>
				<span v-if="item.self_requested" class="rb-qi-tag tone-warning" data-test="queue-self">requested by you</span>
				<span v-if="item.simulated" class="rb-qi-tag tone-sim">Simulated run</span>
			</div>
			<dl class="rb-qi-meta">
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
			</dl>
		</header>

		<!-- the host the change acts on, as the server recorded it (a Shuffle change shows SH4's own target below) -->
		<div v-if="host" class="rb-qi-target" role="group" aria-label="Target (as recorded)" data-test="queue-host">
			<p class="rb-qi-target-head">
				<Icon name="carbon:locked" :size="12" />
				Target (as recorded)
			</p>
			<dl>
				<dt>Host</dt>
				<dd class="mono">{{ visibleText(host.hostname) }}</dd>
				<dt>{{ host.labels.customer }}</dt>
				<dd>{{ visibleText(host.customer) }}</dd>
				<dt>{{ host.labels.os }}</dt>
				<dd>{{ visibleText(host.os) }}</dd>
				<template v-if="host.critical">
					<dt>{{ host.labels.critical }}</dt>
					<!-- SBD-10: with mode_changed the card offers no Approve, so the line doesn't describe one -->
					<dd class="critical" data-test="queue-critical">{{ item.mode_changed ? CRITICAL_ASSET : CRITICAL_ASSET_APPROVE }}</dd>
				</template>
			</dl>
		</div>

		<!-- the run page's own card stack: SH4's Shuffle target, the exact inputs as launched, and the approval card -->
		<NodeCards :node-id="item.node_id" :result="run" risk="change" :untrusted :prompt="null" />

		<footer class="rb-qi-foot">
			<n-button size="small" secondary @click="openRun(item.run_id)">
				<template #icon><Icon name="carbon:flow" :size="14" /></template>
				Open run
			</n-button>
			<span class="rb-qi-run">Run <code>{{ visibleText(item.run_id) }}</code></span>
		</footer>
	</article>
</template>

<script setup lang="ts">
// One approval in the queue (D38): who asked, for which playbook, alert and customer, the recorded target, and the
// run page's own cards (NodeCards: SH4's Shuffle target, the inputs as launched, ApprovalCard with its countdown and
// refusal notices). The card decides through a decider bound to THIS item's run (approvalDecider.ts), so Approve,
// Deny and Withdraw use the existing routes with every refusal. Every server value is text (visibleText).
import type { PlaybookApprovalItem, PlaybookApprovalScope } from "@/types/playbooks.d"
import { NButton } from "naive-ui"
import { computed, provide } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import AlertLink from "./AlertLink.vue"
import { ApprovalDeciderKey } from "./approvalDecider"
import { actionLabel, CRITICAL_ASSET, CRITICAL_ASSET_APPROVE, hostTarget, toNodeRun, untrustedRows } from "./approvalsQueue"
import { clockText } from "./blockView"
import Breakable from "./Breakable.vue"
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
const since = computed(() => (props.item.awaiting_since ? clockText(props.item.awaiting_since) : null))
</script>

<style scoped lang="scss">
.rb-qi {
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
.rb-qi-head {
	display: flex;
	flex-direction: column;
	gap: 6px;
}
.rb-qi-title {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 8px;
	min-width: 0;
	.rb-qi-action {
		font-size: 13px;
		font-weight: 700;
		color: var(--rb-fg);
	}
	.rb-qi-name {
		font-size: 12px;
		color: var(--rb-fg-2);
		min-width: 0;
	}
}
.rb-qi-tag {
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
.rb-qi-meta {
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
.rb-qi-target {
	margin: 10px 0 0;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	background: var(--rb-sunken);
	.rb-qi-target-head {
		display: flex;
		align-items: center;
		gap: 4px;
		margin: 0;
		font-size: 11.5px;
		font-weight: 600;
		color: var(--rb-fg-2);
	}
	dl {
		display: grid;
		grid-template-columns: minmax(0, max-content) minmax(0, 1fr);
		gap: 3px 10px;
		margin: 6px 0 0;
		font-size: 12px;
	}
	dt {
		min-width: 0;
		color: var(--rb-fg-2);
		overflow-wrap: anywhere;
	}
	dd {
		margin: 0;
		min-width: 0;
		color: var(--rb-fg);
		white-space: pre-wrap;
		overflow-wrap: anywhere;
		&.mono {
			font-family: var(--rb-mono);
		}
		&.critical {
			font-weight: 600;
			color: var(--rb-ink-error);
		}
	}
}
.rb-qi-foot {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px 12px;
	margin-top: 10px;
	.rb-qi-run {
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
