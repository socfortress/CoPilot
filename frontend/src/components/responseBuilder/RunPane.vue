<template>
	<div class="rb-run-pane rbc-pane">
		<div class="rbc-hd rb-run-head">
			<span class="rb-run-head-label">
				<template v-if="runId">
					<span :title="runId" data-test="run-pane-id">Run #{{ shortId }}</span>
					<time v-if="started" class="rb-run-head-time" :datetime="started.utc" :title="`Started ${started.local} · UTC ${started.utc}`">{{ ` · ${startedText}` }}</time>
				</template>
				<template v-else>New run</template>
			</span>
			<!-- the past runs, in a popover; the count shows while the header has room for it -->
			<RunHistory :count="!runId" />
			<!-- the run as a list of steps, over the canvas and the right pane -->
			<button
				v-if="runId || runExpanded"
				type="button"
				class="rbc-btn rbc-btn--ter rbc-btn--s rbc-btn--i rb-run-expand"
				:class="{ 'rbc-btn--on': runExpanded, 'on': runExpanded }"
				:aria-pressed="runExpanded ? 'true' : 'false'"
				:title="runExpanded ? 'Collapse the run steps' : 'Expand the run into steps'"
				:aria-label="runExpanded ? 'Collapse the run steps' : 'Expand the run into steps'"
				data-test="run-expand"
				@click="runExpanded = !runExpanded"
			>
				<Icon :name="runExpanded ? 'carbon:minimize' : 'carbon:maximize'" :size="13" />
			</button>
			<PaneFoldButton />
		</div>
		<div class="rb-run-body">
			<!-- the run itself: what it acts on, Dry run / Launch / Cancel, then the timeline, with each block's decision
			     (approval, prompt, recovery) under its own row -->
			<section class="rb-run-section rb-run-section--run" aria-label="Run">
				<DebuggerPanel variant="run" :edit-inputs="inputsOpen">
					<!-- what the run acts on: the alert, and (Change) the editor of its alert, customer and entities -->
					<template #runs-on>
						<section class="rbc-fld rb-run-on" aria-label="Runs on">
							<h3 class="rbc-lb rb-run-title">Runs on</h3>
							<!-- one card before and during a run: the alert, how severe it is and since when; with a run open, also the
							     inputs it was given (before one they are listed under the card) -->
							<div class="rbc-card rb-run-card" data-test="run-inputs-line">
								<div class="rb-run-card-head">
									<span class="rbc-tile rb-run-card-icon" :class="{ 'is-none': !alertSummary }"><Icon name="carbon:warning-alt" :size="15" /></span>
									<span class="rb-run-card-what">
										<AlertLink v-if="alertSummary" class="rbc-b6" :alert-id="alertSummary.alert_id" />
										<span v-else class="rbc-b6">No alert</span>
										<span v-if="severity" class="rbc-tag" :class="severity.cls" data-test="run-alert-severity">{{ severity.word }}</span>
									</span>
									<button
										type="button"
										class="rbc-btn rbc-btn--q rbc-btn--s"
										:aria-expanded="inputsOpen ? 'true' : 'false'"
										:aria-controls="INPUTS_ID"
										data-test="run-inputs-toggle"
										@click="runInputsOpen = !inputsOpen"
									>
										{{ inputsOpen ? "Done" : "Change" }}
									</button>
								</div>
								<div v-if="alertSummary" class="rb-run-card-about">
									<span v-if="alertName" class="rb-run-card-name">{{ alertName }}</span>
									<div class="rb-run-card-meta">
										<div v-if="alertMeta" data-test="run-alert-meta">{{ alertMeta }}</div>
										<div v-if="alertWhen" data-test="run-alert-when">{{ alertWhen }}</div>
									</div>
								</div>
								<span v-else-if="!live" class="rb-run-card-meta">Load an alert, or set the customer and the inputs yourself.</span>
								<div v-if="live && inputRows.length" class="rb-run-card-inputs" data-test="run-given-inputs">
									<div v-for="row in inputRows" :key="row.key" class="rb-run-kv">
										<Icon :name="row.icon" :size="14" class="rbc-mu3" />
										<span class="rb-run-kv-k">{{ row.label }}</span>
										<span class="rb-run-kv-v">{{ row.value }}</span>
									</div>
								</div>
							</div>
						</section>
					</template>
					<template #inputs>
						<!-- Change: the customer and the entities the blocks read (the alert number, Load and Clear sit above) -->
						<div v-show="inputsOpen" :id="INPUTS_ID" class="rb-run-editor">
							<RunInputsPanel />
						</div>
						<template v-if="!live">
							<!-- folded: the inputs the next run gets, read-only -->
							<div v-if="!inputsOpen && inputRows.length" class="rbc-fld" data-test="run-inputs-list">
								<span class="rbc-lb">{{ alertSummary ? "Inputs, read from the alert" : "Inputs" }}</span>
								<div v-for="row in inputRows" :key="row.key" class="rb-run-kv">
									<Icon :name="row.icon" :size="14" class="rbc-mu3" />
									<span class="rb-run-kv-k">{{ row.label }}</span>
									<span class="rb-run-kv-v">{{ row.value }}</span>
								</div>
							</div>
							<!-- before a run, what the playbook will do -->
							<section class="rbc-fld rb-run-does" aria-label="Outcome">
								<h3 class="rbc-lb rb-run-title">What this run does</h3>
								<RunOutcome part="outcome" />
							</section>
							<!-- what to fix before a launch: how many, and the first one (the Playbook tab in Build lists them all) -->
							<div v-if="firstIssue" class="rbc-al rbc-al--warn rb-run-issues" role="note" data-test="run-issues">
								<Icon name="carbon:warning-alt" :size="16" class="rbc-al-icon" />
								<div class="rb-run-issues-text">
									<b>{{ issueTotal }} {{ issueTotal === 1 ? "issue" : "issues" }}.</b>
									{{ firstIssue }}
								</div>
							</div>
						</template>
					</template>
					<template #row-after="{ nodeId }">
						<BlockDecisions v-if="decisionNodes.has(nodeId)" :node="decisionNodes.get(nodeId)!" />
					</template>
				</DebuggerPanel>
				<!-- before any timeline row exists (or for a block the timeline doesn't list), the decisions still show -->
				<BlockDecisions v-for="n in unlistedDecisions" :key="n.id" :node="n" />
			</section>
			<!-- how the run ended: its status, id (Copy), who launched it, on which alert and when -->
			<section v-if="live" class="rb-run-section rb-run-outcome" aria-label="Outcome">
				<h3 class="rbc-lb rb-run-title">Outcome</h3>
				<RunOutcome part="outcome" />
			</section>
		</div>
		<!-- Post summary, to the run's alert once it has ended (nothing for a run that posts none) -->
		<RunOutcome part="summary" />
	</div>
</template>

<script setup lang="ts">
// The Run pane: the left pane of the editor in Run mode. Everything a run needs sits here, once: what it runs on
// (the alert's card, and behind "Change" the alert number with Load and Clear and RunInputsPanel), its launch, cancel
// and timeline (DebuggerPanel's `run` half), the decisions it waits for under their own timeline rows
// (BlockDecisions), its past runs (RunHistory, in the header) and its outcome with Post summary (RunOutcome). The
// right pane shows the selected block's result and the run log.
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { computed, useId } from "vue"
import Icon from "@/components/common/Icon.vue"
import { statusLabel } from "@/components/incidentManagement/common/status"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import AlertLink from "./AlertLink.vue"
import BlockDecisions from "./BlockDecisions.vue"
import { clockText, dayText } from "./blockView"
import DebuggerPanel from "./DebuggerPanel.vue"
import PaneFoldButton from "./PaneFoldButton.vue"
import RunHistory from "./RunHistory.vue"
import RunInputsPanel from "./RunInputsPanel.vue"
import RunOutcome from "./RunOutcome.vue"
import { isShuffleAction, isShuffleWorkflow } from "./shuffle"
import { isRollup } from "./subplaybookRuns"
import { visibleText } from "./untrustedText"
import { issueRowText } from "./validationIssues"

const ctx = useBuilderContext()
const { nodes, runId, runStatus, runNodes, running, alertSummary, customerCode, entities, ENTITY_TYPES, runInputsOpen, runExpanded } = ctx

/** A run is open (or its launch is in flight): the pane shows that run; before, what the next run will do. */
const live = computed(() => !!(runId.value || runStatus.value || running.value))

/** The run's id cut to a short handle for the header; the whole id is its title, the outcome's row and the Run log's. */
const shortId = computed(() => (runId.value ?? "").slice(0, 6)) // rb-allow-slice: a run's short handle; the whole id is in its title, the outcome and the Run log
const started = computed(() => clockText(runStatus.value?.created_at))
/** When the run started: the time of day for a run of today, else its date too. */
const startedText = computed(() => dayText(runStatus.value?.created_at).replace("today ", ""))

// The run inputs editor in full while there is nothing to summarize (no alert, no run); folded once an alert is
// loaded or a run is open. "Change" / "Done" (and the builder's showRunInputs) decide it from then on.
const INPUTS_ID = `rb-run-inputs-${useId()}`
const inputsOpen = computed(() => runInputsOpen.value ?? (!alertSummary.value && !runId.value))

const alertName = computed(() => visibleText(alertSummary.value?.alert_name ?? "").trim())
/** How severe the alert is, as a tag. */
const SEVERITY_CLASS: Record<string, string> = { Critical: "rbc-tag--err", High: "rbc-tag--err", Medium: "rbc-tag--warn", Low: "rbc-tag--info" }
const severity = computed(() => {
	const word = visibleText(alertSummary.value?.severity ?? "")
	return word ? { word, cls: SEVERITY_CLASS[word] ?? "" } : null
})
/** Under the alert's title: its customer (a row of its own once a run is open), where it came from and its status. */
const alertMeta = computed(() => {
	const a = alertSummary.value
	if (!a) return ""
	return [a.customer_code && !live.value ? `customer ${visibleText(a.customer_code)}` : "", a.source ? visibleText(a.source) : "", a.status ? visibleText(statusLabel(a.status)) : ""]
		.filter(Boolean)
		.join(" · ")
})
/** When it was opened, on a line of its own. An alert CoPilot didn't see open has only its latest trigger's time, and says so. */
const alertWhen = computed(() => {
	const opened = dayText(alertSummary.value?.opened_at)
	const seen = dayText(alertSummary.value?.created)
	return opened ? `Opened ${opened}` : seen ? `Last seen ${seen}` : ""
})
/** The inputs that are set, as rows (an icon, a name, the value whole): the entities that are set, then the customer. */
const inputRows = computed(() => {
	const out: { key: string; label: string; icon: string; value: string }[] = []
	for (const e of ENTITY_TYPES) {
		const v = entities[e.key]
		if (v) out.push({ key: e.key, label: e.label, icon: (e as { icon?: string }).icon ?? "carbon:tag", value: visibleText(v) })
	}
	const customer = customerCode.value || alertSummary.value?.customer_code
	if (customer) out.push({ key: "customer", label: "Customer", icon: "carbon:enterprise", value: visibleText(customer) })
	return out
})

// What to fix before a launch (D18, D22), read optionally: a partial context (a spec's) may lack it
const issueTotal = computed(() => ctx.issues?.value?.length ?? 0)
const firstIssue = computed(() => {
	const i = ctx.issues?.value?.[0]
	if (!i) return ""
	const what = visibleText(issueRowText(i))
	return i.nodeId === null ? what : `“${visibleText(i.name)}”: ${what}`
})

/** Whether a block waits for a person: an approval, an answer, a recovery, or a sub-playbook whose inner blocks may. */
function needsDecision(n: FlowNode): boolean {
	const r = n.data.result
	if (!r) return false
	if (n.data.def.type === "subplaybook") return true
	if (isRollup(r)) return false
	if (r.status === "awaiting_approval" || r.status === "running" || r.status === "awaiting_prompt" || r.status === "interrupted") return true
	return r.status === "error" && (isShuffleAction(n.data.def.type) || isShuffleWorkflow(n.data.def.type))
}
/** The canvas blocks with a decision card, by id: the timeline shows each under its own row. */
const decisionNodes = computed(() => new Map(nodes.value.filter(needsDecision).map(n => [n.id, n])))
const listedIds = computed(() => new Set((runNodes.value ?? []).map(r => r.node_id)))
const unlistedDecisions = computed(() => [...decisionNodes.value.values()].filter(n => !listedIds.value.has(n.id)))
</script>

<style scoped lang="scss">
.rb-run-pane { flex: 1; min-width: 0; }

/* the title, History, the expanded view and the fold control, in one row; a long title wraps under them */
.rb-run-head { flex-wrap: wrap; }
.rb-run-head-label { flex: 1 1 96px; min-width: 0; overflow-wrap: anywhere; }
.rb-run-head-time { font-weight: 500; color: var(--rb-fg-3); }

.rb-run-body { flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent; }
.rb-run-section { min-width: 0; flex: none; }
/* a group's label is a heading here: the label's own face, not the page's heading face */
.rb-run-title { margin: 0; font-family: var(--font-family); }

/* the alert's card: its head, what it says, then (a run open) the inputs under a line */
.rb-run-card { display: flex; flex-direction: column; gap: 10px; min-width: 0; padding: 12px; }
.rb-run-card-head { display: flex; align-items: center; gap: 10px; min-width: 0; }
.rb-run-card-head > .rbc-btn { margin-right: -8px; }
.rb-run-card-icon { --rbc-c: var(--warning-color); --rbc-ci: var(--rb-ink-warning); &.is-none { --rbc-c: var(--rb-fg-3); --rbc-ci: var(--rb-fg-3); } }
.rb-run-card-what {
	flex: 1 1 0; min-width: 0; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; overflow-wrap: anywhere;
	/* the alert's number is a link to its page: the card's ink, a quiet underline */
	:deep(.rb-alert-link) { color: inherit; text-decoration-color: var(--rb-line); text-underline-offset: 3px; }
	:deep(.rb-alert-link:hover) { text-decoration-color: currentcolor; }
}
.rb-run-card-about { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.rb-run-card-name { min-width: 0; line-height: 1.4; overflow-wrap: anywhere; }
.rb-run-card-meta { min-width: 0; font-size: 11px; line-height: 1.5; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-run-card-inputs { padding-top: 6px; border-top: 1px solid var(--rb-hair); }

/* an input: its icon, its name, the value whole */
.rb-run-kv { min-height: 26px; display: flex; align-items: flex-start; gap: 10px; min-width: 0; padding: 4px 0; > :first-child { flex: none; margin-top: 2px; } }
.rb-run-kv-k { flex: none; width: 70px; line-height: 18px; color: var(--rb-fg-2); }
.rb-run-kv-v { flex: 1 1 0; min-width: 0; font: 400 12px/18px var(--rb-mono); overflow-wrap: anywhere; }

.rb-run-issues-text { min-width: 0; overflow-wrap: anywhere; }

/* under the timeline: how the run ended */
.rb-run-outcome { display: flex; flex-direction: column; gap: 6px; padding: 12px; }
</style>
