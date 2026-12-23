<template>
	<div v-if="part !== 'summary' || summaryKind" :class="part === 'summary' ? 'rbc-pf rb-end-foot' : 'rb-end'" :data-test="part === 'summary' ? 'run-summary' : 'run-outcome'">
		<template v-if="part !== 'summary'">
			<!-- A launch is in flight: show progress until the first poll answers, so the panel agrees with the End card -->
			<template v-if="running && runProgress">
				<div class="rb-end-status rb-end-status--icon st-running" :class="`tone-${RUN_STATUS_VIEW.running.tone}`">
					<Icon :name="RUN_STATUS_VIEW.running.icon" :size="14" />
					<span>{{ RUN_STATUS_VIEW.running.word }} · {{ runProgress.done }} of {{ runProgress.total }} done</span>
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
						<span class="rb-end-v rb-end-v--id">
							<code class="rb-end-mono"><Breakable :text="runId || ''" mono /></code>
							<button
								v-if="runId"
								type="button"
								class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-end-copy"
								title="Copy the run id"
								aria-label="Copy the run id"
								@click="copyRunId"
							>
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
			</template>
			<!-- before a run: what the playbook will do, each figure in its tone (a close red, data sent out amber) -->
			<template v-else>
				<div v-if="chips.length" class="rb-end-chips">
					<span v-for="c in chips" :key="c.key" class="rbc-tag rb-end-chip" :class="[`tone-${c.tone}`, tagTone(c)]">
						<Icon v-if="c.tone !== 'muted'" :name="c.icon" :size="12" />
						<span>{{ c.text }}</span>
					</span>
				</div>
				<p v-else class="rb-end-none">Add some blocks to see what this playbook will do.</p>
			</template>
		</template>

		<!-- Post summary (CF-5): offered once the run is final; before that, said as what comes; once posted, who posted
		     it and when, as full-contrast text that wraps (never a faded, cut-off disabled button) -->
		<template v-if="part !== 'outcome' && summaryKind">
			<div v-if="summaryKind === 'posted'" class="rb-end-posted" data-testid="rb-summary-posted" :title="summaryPostedHint || undefined">
				<Icon name="carbon:checkmark-outline" :size="14" />
				<span>{{ summaryButtonLabel }}</span>
			</div>
			<div v-else class="rb-end-actions">
				<button
					type="button"
					class="rbc-btn rbc-btn--ter rbc-btn--s"
					data-test="post-summary"
					:disabled="summaryKind === 'pending' || postingSummary"
					:aria-busy="postingSummary ? 'true' : undefined"
					:aria-describedby="NOTE_ID"
					:title="summaryKind === 'ready' && runAlertId ? `Posts a customer-visible comment on alert #${runAlertId}` : undefined"
					@click="postSummary"
				>
					<Icon name="carbon:document-add" :size="13" />
					{{ summaryButtonLabel }}
				</button>
				<span :id="NOTE_ID" class="rb-end-sum-note">{{ summaryNote }}</span>
			</div>
		</template>
	</div>
</template>

<script setup lang="ts">
// The run's outcome (the End block's view): its status line, id, who launched it, on which alert, when, why it
// ended, and Post summary once it has. Before a run, what the playbook will do. The Run pane shows it in two parts:
// `outcome` (before a run under "What this run does", then under the timeline) and `summary` (the pane's footer: the
// one place a run's summary is posted from). Without `part` it is both, one under the other.
import { useMessage } from "naive-ui"
import { computed, useId } from "vue"
import Icon from "@/components/common/Icon.vue"
import { SUMMARY_FINAL_STATUSES } from "@/views/responseBuilder/summaryPost"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import AlertLink from "./AlertLink.vue"
import { clockText, dryRunTally, RUN_STATUS_VIEW, runEndNotice, runStatusView } from "./blockView"
import Breakable from "./Breakable.vue"
import { writeClipboard } from "./clipboard"
import { runOutcomeText } from "./graphView"
import { onlyWaitsForShuffleInput } from "./shuffleWaiting"

defineProps<{ part?: "outcome" | "summary" }>()

const { running, runProgress, runStatus, runId, runAlertId, summaryButton, summaryButtonLabel, summaryPostedHint, postingSummary, postSummary, chips }
	= useBuilderContext()

const message = useMessage()

/** A chip's tone as the Console tag's (a muted chip is the plain tag). */
const TAG_TONE: Record<string, string> = { primary: "rbc-tag--pri", warning: "rbc-tag--warn", error: "rbc-tag--err", info: "rbc-tag--info", success: "rbc-tag--ok" }
/** A change that waits for an approval is a caution, not a failure: the warning tag with its lock (a close stays red). */
function tagTone(c: { key: string; tone: string }): string {
	return c.key === "change" ? "rbc-tag--warn" : (TAG_TONE[c.tone] ?? "")
}
const NOTE_ID = `rb-end-sum-note-${useId()}`

// What the summary part shows: who posted it; the button, ready; the button, off, while a run that will get one is
// not final yet; nothing for a run that gets none (a dry run, a run of no alert, a run this analyst can't post for).
const summaryKind = computed<"posted" | "ready" | "pending" | null>(() => {
	const s = runStatus.value
	if (!s) return null
	if (summaryButton.value === "posted") return "posted"
	if (summaryButton.value === "ready") return "ready"
	if (s.dry_run === true || runAlertId.value == null || SUMMARY_FINAL_STATUSES.includes(s.status)) return null
	return "pending"
})
const summaryNote = computed(() => {
	const alert = runAlertId.value ? `alert #${runAlertId.value}` : "the alert"
	if (postingSummary.value) return `Posting to ${alert}`
	return summaryKind.value === "pending" ? `to ${alert}, when the run ends` : `to ${alert}: a comment its customer can read`
})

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
.rb-end { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.rb-end-status {
	padding: 6px 8px; border-radius: var(--rb-rs); font-size: 12px; font-weight: 600; line-height: 1.4; overflow-wrap: anywhere;
	color: var(--rb-fg-2); background: var(--rb-fill);
	&.rb-end-status--icon { display: flex; align-items: flex-start; gap: 6px; > :first-child { flex-shrink: 0; margin-top: 1px; } }
	&.st-dry { color: var(--rb-ink-info); background: color-mix(in srgb, var(--info-color) 14%, transparent); }
	&.st-dry-refused { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); }
	/* DE-9: the tone comes from the shared run-status vocabulary (runStatusView); the st-* classes only mark the status */
	&.tone-success { color: var(--rb-ink-success); background: color-mix(in srgb, var(--success-color) 14%, transparent); }
	&.tone-info { color: var(--rb-ink-info); background: color-mix(in srgb, var(--info-color) 14%, transparent); }
	&.tone-error { color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 14%, transparent); }
	&.tone-warning { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); }
	&.tone-muted { color: var(--rb-fg-2); background: var(--rb-fill); }
}
.rb-end-reason {
	margin: 0; font-size: 12px; line-height: 1.45; overflow-wrap: anywhere; color: var(--rb-fg-2);
	&.tone-error { color: var(--rb-ink-error); }
	&.tone-warning { color: var(--rb-ink-warning); }
}
.rb-end-rows { display: flex; flex-direction: column; gap: 4px; }
.rb-end-row { display: flex; align-items: baseline; gap: 8px; min-width: 0; min-height: 22px; }
.rb-end-k { flex-shrink: 0; width: 76px; font-size: 12px; color: var(--rb-fg-2); }
.rb-end-v {
	display: flex; align-items: center; flex-wrap: wrap; gap: 4px; min-width: 0; overflow-wrap: anywhere;
	font-size: 12px; color: var(--rb-fg);
}
/* the run's id wraps beside its Copy button, which stays on the first line */
.rb-end-v--id { flex: 1 1 0; flex-wrap: nowrap; align-items: flex-start; code { min-width: 0; } .rb-end-copy { flex: none; margin-top: -3px; } }
.rb-end-mono { padding: 0; background: none; font-family: var(--rb-mono); font-size: 12px; }
.rb-end-posted {
	display: flex; align-items: flex-start; gap: 6px; min-width: 0; overflow-wrap: anywhere;
	font-size: 12px; font-weight: 600; line-height: 1.45; color: var(--rb-ink-success);
	:deep(svg) { flex-shrink: 0; margin-top: 2px; }
	span { min-width: 0; }
}
.rb-end-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; flex: 1 1 auto; }
.rb-end-sum-note { flex: 1 1 100px; min-width: 0; font-size: 11px; line-height: 1.4; color: var(--rb-fg-3); overflow-wrap: anywhere; }
.rb-end-none { margin: 0; font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); }
.rb-end-chips { display: flex; flex-wrap: wrap; gap: 6px; }
/* a chip can be a whole sentence (where indicators are sent): it wraps */
.rb-end-chip { flex: 0 1 auto; min-width: 0; overflow-wrap: anywhere; :deep(svg) { flex-shrink: 0; } }
</style>
