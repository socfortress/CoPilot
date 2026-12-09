<template>
	<div class="rb-sh-target" role="group" :aria-label="title" data-test="shuffle-approval-target">
		<div class="rb-sh-target-head" data-test="sh-title">
			<Icon name="carbon:flow-connection" :size="12" />
			<span>{{ title }}</span>
		</div>
		<!-- SBD-5: a note (icon + words), never the muted "nothing here" line: there is no record to compare against -->
		<p v-if="view.kind === 'unavailable'" class="rb-sh-target-unavailable" role="note" data-test="sh-unavailable">
			<Icon name="carbon:warning-alt" :size="12" />
			<span>{{ SNAPSHOT_UNAVAILABLE_TEXT }}</span>
		</p>
		<dl v-else-if="view.kind === 'action'" class="rb-sh-target-list">
			<dt>Shuffle app</dt>
			<dd data-test="sh-app">{{ visibleText(view.version ? `${view.app} ${view.version}` : view.app) }}</dd>
			<dt>Action</dt>
			<dd data-test="sh-action">
				<span v-if="view.title" class="rb-sh-target-title">{{ visibleText(view.title) }}</span>
				<code class="rb-sh-target-ident"><Breakable :text="view.action" mono /></code>
			</dd>
			<dt>Risk</dt>
			<dd data-test="sh-risk">
				<span class="rb-sh-target-risk" :class="`tone-${SHUFFLE_RISK_BADGE[view.risk].tone}`">
					<Icon :name="SHUFFLE_RISK_BADGE[view.risk].icon" :size="11" />
					{{ view.riskWord }}
				</span>
			</dd>
			<dt>Shuffle's hints</dt>
			<dd data-test="sh-hints">{{ view.hints.length ? view.hints.join(" · ") : "Shuffle gave no hints" }}</dd>
			<dt>Credential</dt>
			<dd data-test="sh-credential">{{ visibleText(view.credential) }}</dd>
			<dt>Runner</dt>
			<dd data-test="sh-runner">{{ visibleText(view.runner) }}</dd>
		</dl>
		<template v-else-if="view.kind === 'workflow'">
			<dl class="rb-sh-target-list">
				<dt>Workflow</dt>
				<dd data-test="sh-workflow">{{ visibleText(view.name) }}</dd>
				<dt>{{ WORKFLOW_EDITED_LABEL }}</dt>
				<dd data-test="sh-edited">
					<span v-if="view.edited" :title="view.edited.utc">{{ view.edited.local }}</span>
					<template v-else>{{ view.editedRaw ? visibleText(view.editedRaw) : NOT_RECORDED }}</template>
				</dd>
			</dl>
			<ShuffleWorkflowSteps v-if="view.steps.length" :steps="view.steps" :total="view.total" />
			<p v-else class="rb-sh-target-none">
				{{ view.total ? `The record lists none of its ${view.total.toLocaleString()} steps.` : "No steps were recorded." }}
			</p>
			<dl class="rb-sh-target-list">
				<dt>{{ ROUTES_LABEL }}</dt>
				<dd data-test="sh-routes">
					<ul v-if="view.routes && view.routes.length" class="rb-sh-target-routes">
						<li v-for="(route, i) in view.routes" :key="i" data-test="sh-route">
							<bdi>{{ visibleText(route) }}</bdi>
						</li>
					</ul>
					<span v-else-if="view.routes" data-test="sh-routes-none">{{ NO_ROUTES_TEXT }}</span>
					<span v-else data-test="sh-routes-unrecorded">{{ NOT_RECORDED }}</span>
					<p v-if="view.routesMore" class="rb-sh-target-none" data-test="sh-routes-more">{{ MORE_ROUTES_TEXT }}</p>
				</dd>
			</dl>
		</template>
	</div>
</template>

<script setup lang="ts">
// SH4: what Approve runs in Shuffle, from the run's own record of the queued change (its snapshot), never from the
// canvas: the app and version, the action, its risk and Shuffle's hints in words, the credential and the runner, or a
// workflow's name and steps. Every value is Shuffle's text, shown through mustache, never as markup. A field the record
// doesn't carry reads "not recorded", never as a fact ("None" only when the record says none).
// SBD-2: a workflow's routes (SB-2 `dest_keys`: where its steps send CoPilot's argument, each route as Shuffle's text in
// a <bdi>, never cut) and Shuffle's edited stamp (local time, UTC in the title).
// SBD-5: a snapshot CoPilot couldn't read as it was queued says so (approving compares against Shuffle now), never a
// card of "not recorded" fields.
import type { ShuffleSnapshotView } from "./shuffle"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"
import {
	MORE_ROUTES_TEXT,
	NO_ROUTES_TEXT,
	NOT_RECORDED,
	ROUTES_LABEL,
	SHUFFLE_RISK_BADGE,
	SNAPSHOT_UNAVAILABLE_TEXT,
	WORKFLOW_EDITED_LABEL
} from "./shuffle"
import ShuffleWorkflowSteps from "./ShuffleWorkflowSteps.vue"
import { visibleText } from "./untrustedText"

const props = defineProps<{ view: ShuffleSnapshotView }>()

const RECORDED_TITLE = "What Approve runs in Shuffle (as recorded)"
// SBD-5: nothing was recorded for an unavailable snapshot, so its title never says "(as recorded)"
const UNRECORDED_TITLE = "What Approve runs in Shuffle"
const title = computed(() => (props.view.kind === "unavailable" ? UNRECORDED_TITLE : RECORDED_TITLE))
</script>

<style scoped lang="scss">
.rb-sh-target {
	margin: 10px 0 0;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	background: var(--rb-surface);
	overflow-wrap: anywhere;
	.rb-sh-target-head {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		font-size: 11.5px;
		font-weight: 600;
		color: var(--rb-ink-warning);
	}
	.rb-sh-target-unavailable {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		margin: 6px 0 0;
		font-size: 11.5px;
		color: var(--rb-ink-warning);
	}
	.rb-sh-target-list {
		display: grid;
		grid-template-columns: minmax(0, max-content) minmax(0, 1fr);
		gap: 3px 10px;
		margin: 6px 0 0;
		font-size: 12px;
		dt {
			min-width: 0;
			color: var(--rb-fg-2);
		}
		dd {
			margin: 0;
			min-width: 0;
			color: var(--rb-fg);
			white-space: pre-wrap;
		}
	}
	.rb-sh-target-title {
		display: block;
	}
	.rb-sh-target-ident {
		font-family: var(--rb-mono);
		font-size: 11.5px;
	}
	.rb-sh-target-risk {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		padding: 0 6px;
		border-radius: 999px;
		font-size: 11px;
		line-height: 18px;
	}
	.rb-sh-target-routes {
		margin: 0;
		padding-left: 16px;
		list-style: disc;
		font-family: var(--rb-mono);
		font-size: 11.5px;
		overflow-wrap: anywhere;
		white-space: pre-wrap;
	}
	.rb-sh-target-none {
		margin: 4px 0 0;
		font-size: 11.5px;
		color: var(--rb-fg-2);
	}
}
.tone-success {
	color: var(--rb-ink-success);
	background: color-mix(in srgb, var(--success-color) var(--rb-tint), transparent);
}
.tone-primary {
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
}
.tone-error {
	color: var(--rb-ink-error);
	background: color-mix(in srgb, var(--error-color) var(--rb-tint), transparent);
}
</style>
