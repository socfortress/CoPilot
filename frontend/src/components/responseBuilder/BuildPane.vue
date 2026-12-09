<template>
	<div class="rb-build-pane">
		<!-- Add mode: the Apps & Actions browser -->
		<template v-if="leftView === 'add'">
			<div class="rb-build-head">
				<Icon name="carbon:add-alt" :size="15" />
				<span>Add block</span>
				<PaneFoldButton />
			</div>
			<div class="rb-build-browser">
				<AppsBrowser
					ref="browser"
					:catalog="cat"
					:add-after-label
					:open-run-inputs="openRunInputs ?? null"
					@add="(entry, where) => addEntry(entry, where)"
					@clear-add-after="clearAddAfter"
				/>
			</div>
		</template>

		<!-- Configure Start: the run inputs -->
		<template v-else-if="leftView === 'start'">
			<div class="rb-build-head rb-build-head-config">
				<button class="rb-back" title="Back to Add block (Esc)" @click="selectedId = null">
					<Icon name="carbon:arrow-left" :size="15" />
				</button>
				<Icon name="carbon:play-filled-alt" :size="15" />
				<span class="rb-build-head-label">Start · run inputs</span>
				<PaneFoldButton />
			</div>
			<div class="rb-build-config">
				<RunInputsPanel />
			</div>
		</template>

		<!-- The End block: the run's outcome, or the writes/changes before one -->
		<template v-else-if="leftView === 'end'">
			<div class="rb-build-head rb-build-head-config">
				<button class="rb-back" title="Back to Add block (Esc)" @click="selectedId = null">
					<Icon name="carbon:arrow-left" :size="15" />
				</button>
				<Icon name="carbon:flag" :size="15" />
				<span class="rb-build-head-label">End</span>
				<PaneFoldButton />
			</div>
			<div class="rb-build-config rb-end">
				<!-- A launch is in flight: show progress until the first poll answers, so the panel agrees with the End card -->
				<template v-if="running && runProgress">
					<div class="rb-end-status rb-end-status--icon st-running" :class="`tone-${RUN_STATUS_VIEW.running.tone}`">
						<Icon :name="RUN_STATUS_VIEW.running.icon" :size="14" />
						<span>{{ RUN_STATUS_VIEW.running.word }} · {{ runProgress.done }} of {{ runProgress.total }} done</span>
					</div>
					<div class="rb-end-actions">
						<n-button size="small" tertiary @click="openDebugger">
							<template #icon><Icon name="carbon:debug" :size="15" /></template>
							Open debugger
						</n-button>
					</div>
				</template>
				<template v-else-if="runStatus">
					<!-- DE-3: a dry run executed nothing: never "succeeded", never green -->
					<!-- DE-9: every status line is the shared run-status vocabulary (runStatusView: icon + word + tone) -->
					<div
						v-if="dryOutcome"
						class="rb-end-status rb-end-status--icon"
						:class="[dryOutcome.tone === 'warning' ? 'st-dry-refused' : 'st-dry', `tone-${dryOutcome.tone}`]"
					>
						<Icon :name="dryOutcome.icon" :size="14" />
						<span>{{ dryOutcome.text }}</span>
					</div>
					<div
						v-else-if="runStatus.dry_run && dryStatusView"
						class="rb-end-status rb-end-status--icon"
						:class="[`st-${runStatus.status}`, `tone-${dryStatusView.tone}`]"
					>
						<Icon :name="dryStatusView.icon" :size="14" />
						<span>{{ dryStatusView.word }} · {{ dryWouldRun }} of {{ runStatus.node_count }} would run</span>
					</div>
					<!-- SB-15: a run whose interrupted blocks all wait for a User Input answer in Shuffle is waiting, not "Interrupted" -->
					<div
						v-else-if="waitsForShuffleInput && runView"
						class="rb-end-status rb-end-status--icon st-interrupted"
						:class="`tone-${runView.tone}`"
						data-testid="rb-end-waiting"
					>
						<Icon :name="runView.icon" :size="14" />
						<span>{{ runView.word }} · {{ runStatus.ok_count }} of {{ runStatus.node_count }} succeeded</span>
					</div>
					<div v-else-if="runView" class="rb-end-status rb-end-status--icon" :class="[`st-${runStatus.status}`, `tone-${runView.tone}`]">
						<Icon :name="runView.icon" :size="14" />
						<span>{{ runView.word }} · {{ runStatus.ok_count }} of {{ runStatus.node_count }} succeeded</span>
					</div>
					<!-- RB-5 / RB-6: why the run ended, when the status word can't say it (an internal error; a changed endpoint mode) -->
					<p v-if="endNotice" class="rb-end-reason" :class="`tone-${endNotice.view.tone}`" role="status" data-testid="rb-end-reason">
						{{ endNotice.reason }}
					</p>
					<div class="rb-end-rows">
						<div class="rb-end-row">
							<span class="rb-end-k">Run</span>
							<span class="rb-end-v">
								<code class="rb-end-mono"><Breakable :text="runId || ''" mono /></code>
								<button v-if="runId" class="rb-end-copy" title="Copy the run id" @click="copyRunId">
									<Icon name="carbon:copy" :size="13" />
								</button>
							</span>
						</div>
						<div v-if="runStatus.created_by" class="rb-end-row">
							<span class="rb-end-k">Launched by</span>
							<span class="rb-end-v"><Breakable :text="runStatus.created_by" /></span>
						</div>
						<div v-if="runStatus.alert_id" class="rb-end-row">
							<span class="rb-end-k">Alert</span>
							<span class="rb-end-v"><AlertLink :alert-id="runStatus.alert_id">#{{ runStatus.alert_id }}</AlertLink></span>
						</div>
						<!-- DE-9: local time without milliseconds; the UTC ISO time in the title and datetime -->
						<div v-if="started" class="rb-end-row">
							<span class="rb-end-k">Started</span>
							<time class="rb-end-v rb-end-mono" :datetime="started.utc" :title="`UTC ${started.utc}`">{{ started.local }}</time>
						</div>
						<div v-if="finished" class="rb-end-row">
							<span class="rb-end-k">Finished</span>
							<time class="rb-end-v rb-end-mono" :datetime="finished.utc" :title="`UTC ${finished.utc}`">{{ finished.local }}</time>
						</div>
					</div>
					<!-- CF-5: once posted, who posted the summary and when, as full-contrast text that wraps (never a faded,
					     cut-off disabled button) -->
					<div v-if="summaryButton === 'posted'" class="rb-end-posted" data-testid="rb-summary-posted" :title="summaryPostedHint || undefined">
						<Icon name="carbon:checkmark-outline" :size="14" />
						<span>{{ summaryButtonLabel }}</span>
					</div>
					<div class="rb-end-actions">
						<n-button
							v-if="summaryButton === 'ready'"
							size="small"
							tertiary
							:loading="postingSummary"
							:title="runAlertId ? `Posts a customer-visible comment on alert #${runAlertId}` : undefined"
							@click="postSummary"
						>
							<template #icon><Icon name="carbon:document-add" :size="15" /></template>
							{{ summaryButtonLabel }}
						</n-button>
						<n-button size="small" tertiary @click="openDebugger">
							<template #icon><Icon name="carbon:debug" :size="15" /></template>
							Open debugger
						</n-button>
					</div>
				</template>
				<template v-else>
					<p class="rb-end-none">No run yet. This is where the playbook finishes.</p>
					<div v-if="chips.length" class="rb-end-chips">
						<span v-for="c in chips" :key="c.key" class="rb-end-chip" :class="`tone-${c.tone}`">
							<Icon :name="c.icon" :size="12" />
							<span>{{ c.text }}</span>
						</span>
					</div>
					<p v-else class="rb-end-none">Add some blocks to see what this playbook will do.</p>
				</template>
			</div>
		</template>

		<!-- Configure mode: the selected block's settings. BlockConfig renders its own header (name,
		     App › Action breadcrumb and Close), so this view adds no second header/back strip of its own. -->
		<template v-else>
			<div class="rb-build-config">
				<BlockConfig />
			</div>
		</template>
	</div>
</template>

<script setup lang="ts">
// The Build pane (SOAR_BUILDER_DESIGN.md section 2.2): the left pane of the editor, in four views driven by
// leftView (D10): Add (the Apps & Actions browser), Start (the run inputs, RunInputsPanel), End (the run's
// outcome and Post summary / Open debugger), and Configure (the selected block's settings). Start and End are
// reached by selecting the Start / End anchors on the canvas (the top bar's alert chip selects Start).
import { NButton, useMessage } from "naive-ui"
import { computed, nextTick, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import AlertLink from "./AlertLink.vue"
import AppsBrowser from "./AppsBrowser.vue"
import BlockConfig from "./BlockConfig.vue"
import { clockText, dryRunTally, RUN_STATUS_VIEW, runEndNotice, runStatusView } from "./blockView"
import Breakable from "./Breakable.vue"
import { writeClipboard } from "./clipboard"
import { runOutcomeText } from "./graphView"
import PaneFoldButton from "./PaneFoldButton.vue"
import RunInputsPanel from "./RunInputsPanel.vue"
import { onlyWaitsForShuffleInput } from "./shuffleWaiting"

const {
	leftView,
	selectedId,
	cat,
	addAfterLabel,
	addEntry,
	clearAddAfter,
	openRunInputs,
	running,
	runProgress,
	runStatus,
	runId,
	runAlertId,
	summaryButton,
	summaryButtonLabel,
	summaryPostedHint,
	postingSummary,
	postSummary,
	chips,
	openDebugger
} = useBuilderContext()

const message = useMessage()

// D11: when a picker row (Action/Playbook) switches the pane to Add with an anchor set, put the cursor in the
// Add browser's search so the analyst can type the action straight away. Defensive (`?.`) so the pane still
// mounts when the browser is stubbed.
const browser = ref<{ focusSearch?: () => void } | null>(null)
// Watch the anchor label too, not only leftView: a picker row opened from a "+" (no block selected) leaves
// leftView already "add", so only addAfterLabel changes — without it the search would never gain focus.
watch(
	() => [leftView.value, addAfterLabel.value],
	([view, anchor]) => {
		if (view === "add" && anchor) nextTick(() => browser.value?.focusSearch?.())
	}
)

// DE-9: the run's status in the shared vocabulary (word + icon + tone), as Recent runs and the Data pane say it
const runView = computed(() => {
	const s = runStatus.value
	if (!s) return null
	return runStatusView(s.status, { dryRun: s.dry_run === true, okCount: s.ok_count, nodeCount: s.node_count, nodes: s.nodes })
})
// RB-5 / RB-6: the fixed reason a failed run (or one stopped by a changed endpoint mode) shows under its status line
const endNotice = computed(() => runEndNotice(runStatus.value))
// a dry run not finished yet: its status word as such ("Failed · 3 of 4 would run"), never "Dry run finished"
const dryStatusView = computed(() => (runStatus.value ? runStatusView(runStatus.value.status) : null))

// DE-3: a finished dry run reads the End card's own sentence ("Dry run finished — N of M blocks would run"), in the
// info tone; any other dry run says how many blocks would run so far, never "succeeded".
const dryOutcome = computed(() => {
	const s = runStatus.value
	if (!s || s.dry_run !== true || s.status !== "completed") return null
	return runOutcomeText(s.status, true, s.ok_count, s.node_count, s.nodes)
})
// SB-15: a real run that is interrupted only by blocks waiting for a User Input answer in Shuffle
const waitsForShuffleInput = computed(() => {
	const s = runStatus.value
	return !!s && s.dry_run !== true && s.status === "interrupted" && onlyWaitsForShuffleInput(s.nodes)
})
const dryWouldRun = computed(() => dryRunTally(runStatus.value?.nodes, runStatus.value?.ok_count ?? 0).wouldRun)

const started = computed(() => clockText(runStatus.value?.created_at))
const finished = computed(() => clockText(runStatus.value?.completed_at))

async function copyRunId() {
	if (!runId.value) return
	const ok = await writeClipboard(runId.value)
	message[ok ? "success" : "error"](ok ? "Run id copied" : "Couldn't copy the run id")
}
</script>

<style scoped lang="scss">
.rb-build-pane { flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; }

.rb-build-head {
	display: flex; align-items: center; gap: 7px; flex-shrink: 0; padding: 9px 12px;
	border-bottom: 1px solid var(--rb-line); font-size: 12px; font-weight: 700; color: var(--rb-fg-2);
	text-transform: uppercase; letter-spacing: 0.04em;
	.rb-back {
		display: flex; align-items: center; justify-content: center; width: 24px; height: 24px; flex-shrink: 0;
		border: 1px solid var(--rb-line); border-radius: 6px; background: var(--rb-surface); color: var(--rb-fg-2); cursor: pointer;
		&:hover { color: var(--primary-color); border-color: var(--primary-color); }
	}
	.rb-build-head-label { min-width: 0; overflow-wrap: anywhere; text-transform: none; letter-spacing: 0; font-size: 13px; }
}
.rb-build-head-config { justify-content: flex-start; }

.rb-build-browser { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.rb-build-config { flex: 1; min-height: 0; overflow-y: auto; }

.rb-end { padding: 12px 14px; }
.rb-end-status {
	font-size: 13px; font-weight: 700; margin-bottom: 12px; padding: 7px 10px; border-radius: 8px;
	color: var(--rb-fg-2); background: var(--rb-sunken);
	&.rb-end-status--icon { display: flex; align-items: flex-start; gap: 6px; > :first-child { flex-shrink: 0; margin-top: 2px; } }
	&.st-dry { color: var(--rb-ink-info); background: color-mix(in srgb, var(--info-color) 14%, transparent); }
	&.st-dry-refused { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); }
	/* DE-9: the tone comes from the shared run-status vocabulary (runStatusView); the st-* classes only mark the status */
	&.tone-success { color: var(--rb-ink-success); background: color-mix(in srgb, var(--success-color) 14%, transparent); }
	&.tone-info { color: var(--rb-ink-info); background: color-mix(in srgb, var(--info-color) 14%, transparent); }
	&.tone-error { color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 14%, transparent); }
	&.tone-warning { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); }
	&.tone-muted { color: var(--rb-fg-2); background: var(--rb-sunken); }
}
.rb-end-reason {
	margin: -6px 0 12px; font-size: 12px; line-height: 1.45; overflow-wrap: anywhere; color: var(--rb-fg-2);
	&.tone-error { color: var(--rb-ink-error); }
	&.tone-warning { color: var(--rb-ink-warning); }
}
.rb-end-rows { display: flex; flex-direction: column; gap: 8px; margin-bottom: 14px; }
.rb-end-row { display: flex; gap: 8px; min-width: 0; }
.rb-end-k { flex-shrink: 0; width: 84px; font-size: 11.5px; font-weight: 600; color: var(--rb-fg-2); }
.rb-end-v {
	display: flex; align-items: center; flex-wrap: wrap; gap: 5px; min-width: 0; overflow-wrap: anywhere;
	font-size: 12.5px; color: var(--rb-fg);
}
.rb-end-mono { font-family: var(--rb-mono); font-size: 12px; }
.rb-end-copy {
	display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; width: 22px; height: 22px;
	border: none; border-radius: 5px; background: transparent; color: var(--rb-fg-2); cursor: pointer;
	&:hover { background: var(--rb-hover); color: var(--primary-color); }
}
.rb-end-posted {
	display: flex; align-items: flex-start; gap: 6px; min-width: 0; margin-bottom: 10px; overflow-wrap: anywhere;
	font-size: 12.5px; font-weight: 600; line-height: 1.45; color: var(--rb-ink-success);
	:deep(svg) { flex-shrink: 0; margin-top: 2px; }
	span { min-width: 0; }
}
.rb-end-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.rb-end-none { font-size: 12.5px; color: var(--rb-fg-2); margin: 0 0 10px; line-height: 1.5; }
.rb-end-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.rb-end-chip {
	display: inline-flex; align-items: center; gap: 5px; min-width: 0; overflow-wrap: anywhere;
	font-size: 11.5px; font-weight: 600; padding: 2px 9px; border-radius: 999px;
	color: var(--rb-fg-2); background: var(--rb-sunken);
	&.tone-primary { color: var(--rb-ink-primary); background: color-mix(in srgb, var(--primary-color) 14%, transparent); }
	&.tone-warning { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); }
	&.tone-error { color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 14%, transparent); }
}
</style>
