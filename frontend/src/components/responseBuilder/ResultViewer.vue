<template>
	<div class="rv" :class="[`tone-${status.tone}`, { 'rv-full-body': full }]">
		<div class="rv-head">
			<span class="rv-name"><Breakable :text="label" mono /></span>
			<span class="rv-status" :class="`chip-${status.tone}`">
				<Icon :name="status.icon" :size="12" />
				<span>{{ status.word }}</span>
			</span>
			<span v-if="duration" class="rv-meta rv-num">{{ duration }}</span>
			<n-button v-if="!full" size="tiny" secondary class="rv-open" @click="fullOpen = true">
				<template #icon>
					<Icon name="carbon:launch" :size="14" />
				</template>
				Open full view
			</n-button>
		</div>
		<!-- SBD-11: what the status word can't say (fixed CoPilot text) -->
		<p v-if="status.hint" class="rv-status-hint" data-test="rv-status-hint">{{ status.hint }}</p>
		<div v-if="started || finished || took || decidedBy" class="rv-times">
			<span v-if="started" class="rv-meta">
				Started
				<time class="rv-num" :datetime="started.utc" :title="`UTC ${started.utc}`">{{ started.local }}</time>
			</span>
			<span v-if="finished" class="rv-meta">
				Finished
				<time class="rv-num" :datetime="finished.utc" :title="`UTC ${finished.utc}`">{{ finished.local }}</time>
			</span>
			<span v-if="took" class="rv-meta">
				Took
				<span class="rv-num">{{ took }}</span>
			</span>
			<span v-if="decidedBy" class="rv-meta">{{ decidedWord }} {{ visibleText(decidedBy) }}</span>
		</div>
		<!-- R21: what the block ran with (redacted and capped by the server) and where each value came from; an older run
		     records none, and nothing shows -->
		<section v-if="inputRows.length" class="rv-inputs" aria-label="Inputs">
			<h4 class="rv-inputs-title">Inputs</h4>
			<dl class="rv-inputs-list">
				<div v-for="row in inputRows" :key="row.name" class="rv-input">
					<dt class="rv-input-name">{{ visibleText(row.name) }}</dt>
					<dd class="rv-input-body">
						<span class="rv-input-value">{{ visibleText(row.value) }}</span>
						<span v-if="row.cut" class="rv-input-cut">{{ row.cut }}</span>
						<span class="rv-input-tags">
							<span v-if="row.chip" class="rv-input-src" :class="row.kind ? `src-${row.kind}` : ''">{{ visibleText(row.chip) }}</span>
							<span v-if="row.untrusted" class="rv-input-untrusted">
								<Icon name="carbon:warning-alt-filled" :size="11" />
								untrusted
							</span>
							<span v-if="row.optional" class="rv-input-opt" data-test="rv-input-optional">{{ OPTIONAL_RUN_TAG }}</span>
							<span v-if="row.defaultUsed" class="rv-input-default" data-test="rv-input-default-used">{{ DEFAULT_USED_TEXT }}</span>
						</span>
					</dd>
				</div>
			</dl>
		</section>

		<p v-if="stable?.summary" class="rv-summary">{{ visibleText(stable.summary) }}</p>

		<!-- RB-10D: a denied or withdrawn block's reason is the decider's own words, not an error (untrusted text) -->
		<p v-if="decisionReason" class="rv-reason" data-test="rv-decision-reason">
			{{ REASON_LABEL }}: <span>{{ visibleText(decisionReason) }}</span>
		</p>
		<pre v-if="stable?.error && !decisionReason" class="rv-err" :class="{ 'rv-err--waiting': userInputStop }">{{ visibleText(stable.error) }}</pre>

		<!-- RB-7D: a (non-Shuffle) loop that stopped early: why, with the server's fixed reason (untrusted text, whole) -->
		<p v-if="loopStop" class="rv-loop-stop" role="note" data-test="rv-loop-stop">
			<StatusChip :view="loopStop.view" />
			<span class="rv-loop-stop-t">{{ visibleText(loopStop.text) }}</span>
		</p>

		<!-- SBD-8: a Shuffle action or workflow block's result was cut by CoPilot (also in "Open full view"); said once in the Data pane -->
		<p v-if="shuffleCut" class="rv-cut" role="note" data-test="rv-shuffle-result-cut">
			<Icon name="carbon:warning-alt" :size="14" />
			<span>
				<strong>{{ RESULT_CUT_BY_COPILOT }}</strong>
				{{ RESULT_CUT_BY_COPILOT_HINT }}
			</span>
		</p>

		<!-- RB-29D: the stored result was cut to its size limit (the server's fixed note, the limit, what was cut); nothing
		     is cut further here, and D21's list notes stay beside the lists they name -->
		<p v-if="resultCut || resultCutMore.length" class="rv-cut" role="note" data-test="rv-result-cut">
			<Icon name="carbon:warning-alt" :size="14" />
			<span>
				<strong v-if="resultCut">{{ visibleText(noteSentence(resultCut.note)) }}</strong>
				<span v-for="(d, i) in resultCutMore" :key="i" class="rv-cut-detail">{{ `${resultCut || i ? " " : ""}${d}.` }}</span>
			</span>
		</p>

		<div v-if="hidden" class="rv-hidden" role="note">
			<Icon name="carbon:warning-alt" :size="14" />
			<span>
				{{ formatCount(hidden) }} {{ hidden === 1 ? "value contains" : "values contain" }} hidden or direction-changing
				characters, shown as ⟨U+XXXX⟩ markers
			</span>
			<n-button size="tiny" secondary @click="findHidden">Find</n-button>
		</div>

		<n-tabs v-if="hasData" v-model:value="tab" type="segment" size="small" class="rv-tabs">
			<n-tab-pane name="summary" tab="Summary" display-directive="show:lazy">
				<JsonTree variant="summary" :data :label :table-keys :truncation :datastore-entries @open-table="openTable" />
			</n-tab-pane>
			<n-tab-pane v-if="lists.length" name="table" :tab="tableTabLabel" display-directive="show:lazy">
				<ResultTable
					v-model:field="field"
					:data
					:fields="lists"
					:label
					:node-id
					:datastore-entries
					:frame-height="full ? 'calc(88vh - 280px)' : '60vh'"
				/>
			</n-tab-pane>
			<n-tab-pane name="json" tab="JSON" display-directive="show:lazy">
				<JsonTree variant="json" :data :label :query="jsonQuery" :datastore-entries :file-name="exportFileName(label, nodeId, 'json')" />
			</n-tab-pane>
		</n-tabs>
		<p v-else-if="!stable?.error" class="rv-empty">{{ emptyText }}</p>

		<n-modal
			v-if="!full"
			v-model:show="fullOpen"
			preset="card"
			class="rb-scope rv-modal"
			title="Block result"
			:style="MODAL_STYLE"
			:content-style="MODAL_CONTENT_STYLE"
		>
			<ResultViewer full :result="stable" :node-id :label :block-labels :node-type :initial-tab="tab" :initial-field="field" />
		</n-modal>
	</div>
</template>

<script setup lang="ts">
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { NButton, NModal, NTabPane, NTabs } from "naive-ui"
import { computed, nextTick, ref, shallowRef, toRaw, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { clockText, durationText, isoMs, nodeDurationPrecision, resultStatusView } from "./blockView"
import Breakable from "./Breakable.vue"
import { decisionReasonOf, REASON_LABEL } from "./decisionReason"
import JsonTree from "./JsonTree.vue"
import { loopStopView } from "./loopStop"
import { durationMsOf, inputRowsOf } from "./nodeIo"
import { DEFAULT_USED_TEXT, OPTIONAL_RUN_TAG } from "./optionalBindings"
import { isPromptData, PROMPT_EXPIRED_EMPTY } from "./promptExpiry"
import { exportFileName } from "./resultExport"
import { formatCount, hiddenCount, listFields, noteSentence, resultCutDetails, resultCutOf, sameResult, truncationNote } from "./resultShape"
import ResultTable from "./ResultTable.vue"
import { isShuffleDatastoreType, isShuffleType, RESULT_CUT_BY_COPILOT, RESULT_CUT_BY_COPILOT_HINT, shuffleResultCut } from "./shuffle"
import { isShuffleStoppedAtInput, isShuffleWaiting } from "./shuffleWaiting"
import StatusChip from "./StatusChip.vue"
import { isRollup } from "./subplaybookRuns"
import { visibleText } from "./untrustedText"
import "./tokens.scss"

type ViewerResult = Partial<PlaybookNodeRun> & { status: string }
type Tab = "summary" | "table" | "json"

const props = withDefaults(
	defineProps<{
		result: ViewerResult | null
		nodeId: string
		/** The block's name: the datapath prefix. */
		label: string
		/** Inside the full-view modal: no "Open full view", a taller table. */
		full?: boolean
		initialTab?: Tab
		initialField?: string | null
		/** Block names by node id, so an input read from an upstream block names it (else its node id). */
		blockLabels?: Record<string, string>
		/** The block's type (else the result's own node_type): a Shuffle datastore block's hidden values show their tag (SB-10). */
		nodeType?: string | null
		/** The Data pane shows ShuffleRunSummary above this viewer, which already says the result was cut (SBD-8): said once. */
		shuffleSummaryShown?: boolean
	}>(),
	{ full: false, initialTab: "summary", initialField: null, blockLabels: () => ({}), nodeType: null, shuffleSummaryShown: false }
)

const MODAL_STYLE = { width: "92vw", height: "88vh" }
const MODAL_CONTENT_STYLE = { overflow: "auto", minHeight: 0 }

// A poll replaces every result object; the viewer keeps its own copy until the result really changes,
// so expansions, pages, sorting and an open popover survive the 1-3 s polls.
const stable = shallowRef<ViewerResult | null>(toRaw(props.result))
watch(
	() => props.result,
	n => {
		const r = n ? toRaw(n) : null
		if (!sameResult(stable.value, r)) stable.value = r
	}
)

const data = computed(() => stable.value?.data)
const decisionReason = computed(() => decisionReasonOf(stable.value))
/** SB-10: the output is a Shuffle datastore block's, whose entries the server may have hidden. */
const datastoreEntries = computed(() => isShuffleDatastoreType(props.nodeType ?? stable.value?.node_type ?? ""))
/** SBD-8: a Shuffle action or workflow block whose kept result CoPilot cut (`result_truncated`). */
// Not while the Shuffle summary above already says it; the full-view modal, which has no summary, always does.
const shuffleCut = computed(
	() =>
		!(props.shuffleSummaryShown && !props.full)
		&& isShuffleType(props.nodeType ?? stable.value?.node_type ?? "")
		&& shuffleResultCut(data.value)
)
const hasData = computed(() => data.value !== undefined && data.value !== null)
/** The block's own note that it cut a list (R46): the Summary row of that list says so. */
const truncation = computed(() => truncationNote(data.value))
// RB-29D: the stored result's own size cut (`result_cut`), and its for-each items each cut to theirs
const resultCut = computed(() => resultCutOf(data.value))
const resultCutMore = computed(() => resultCutDetails(data.value))
const lists = computed(() => listFields(data.value))
const tableKeys = computed(() => lists.value.map(f => f.key))
const tableTabLabel = computed(() => (lists.value.length === 1 ? `Table (${formatCount(lists.value[0].count)} rows)` : `Table (${formatCount(lists.value.length)} lists)`))
const hidden = computed(() => hiddenCount(data.value))
// The block's data too, so an interrupted block that may have run reads so here as on its card (D34).
// DE-3: a dry run's sub-playbook rollup (no data of its own) reads "Would run" here as on its card.
const status = computed(() => resultStatusView(stable.value ?? { status: "pending" }))
// RB-7D: why a (non-Shuffle) loop stopped early, from the server's `data.stopped` (none for a Shuffle or datastore loop)
const loopStop = computed(() => loopStopView(props.nodeType ?? stable.value?.node_type ?? "", stable.value))
// SB-15: a Shuffle run waiting at (or a read stopped at) a User Input step: its text is a wait, not a failure
const userInputStop = computed(() => {
	const r = stable.value
	return !!r && (isShuffleWaiting(r.status, r.data) || isShuffleStoppedAtInput(r.status, r.data))
})

const tab = ref<Tab>(props.initialTab)
const field = ref<string | null>(props.initialField)
const jsonQuery = ref("")
const fullOpen = ref(false)

watch(lists, l => {
	if (!l.length && tab.value === "table") tab.value = "summary"
	if (field.value && !l.some(f => f.key === field.value)) field.value = null
})

/** Statuses a block ends in. A resumed block keeps its old finished_at while it runs or waits again. */
const FINAL_STATUSES = new Set(["ok", "empty", "error", "denied", "expired", "skipped", "blocked", "withdrawn", "cancelled", "dismissed"])

const started = computed(() => clockText(stable.value?.started_at))
/** The finish, only once the block has really finished, and not before it started. */
const finishedMs = computed(() => {
	if (!FINAL_STATUSES.has(stable.value?.status ?? "")) return Number.NaN
	const f = isoMs(stable.value?.finished_at)
	const s = isoMs(stable.value?.started_at)
	return Number.isFinite(s) && f < s ? Number.NaN : f
})
const finished = computed(() => (Number.isFinite(finishedMs.value) ? clockText(stable.value?.finished_at) : null))
const duration = computed(() => {
	const s = isoMs(stable.value?.started_at)
	const f = finishedMs.value
	if (Number.isFinite(s) && Number.isFinite(f)) return durationText(f - s, nodeDurationPrecision(stable.value))
	if (Number.isFinite(s) && stable.value?.status === "running") return "running"
	return ""
})
// R21: read from the live result (not `stable`, whose change test ignores them): the inputs a block ran with and its
// server-measured duration. Both absent on an older run.
const inputRows = computed(() => inputRowsOf(props.result, props.blockLabels))
// RB-19: worded by the one formatter, at the precision the server measured it with.
const took = computed(() => durationText(durationMsOf(props.result), nodeDurationPrecision(props.result)))
const decidedBy = computed(() => stable.value?.decided_by || "")
// PB-5 / PB-10: the row is a Prompt block's (by its answer data or its type), whose decider answered it
const promptRow = computed(() => isPromptData(stable.value?.data) || (props.nodeType ?? stable.value?.node_type) === "prompt")
const decidedWord = computed(() => {
	const s = stable.value?.status
	if (s === "denied") return "Denied by"
	// R17: a cancel stamps the canceller on the awaiting rows it moved; that is no approval.
	if (s === "cancelled") return "Cancelled by"
	// PB-10: an answered prompt was answered, never approved
	if (s === "ok" || s === "error" || s === "empty") return promptRow.value ? "Answered by" : "Approved by"
	return "Decided by"
})
/** Why there is nothing to show, worded by status: only a block that ran "returned no data". */
const emptyText = computed(() => {
	const s = stable.value?.status
	if (!s || s === "pending" || s === "running") return "No result yet"
	if (s === "skipped" || s === "blocked") return "This block didn't run"
	if (s === "denied") return "Not run: approval denied"
	// PB-5: a prompt nobody answered in time expires as a change's approval does, and says so
	if (s === "expired") return promptRow.value ? PROMPT_EXPIRED_EMPTY : "Not run: approval expired"
	if (s === "withdrawn") return "Not run: withdrawn by the launcher"
	if (s === "cancelled") return "Not run: the run was cancelled"
	if (s === "dismissed") return "Not run again: dismissed after an interruption"
	if (s === "interrupted") return "Interrupted: this block may have run part of the way"
	if (s.startsWith("awaiting")) return "Waiting for a decision"
	// D24: a sub-playbook block's status is made from its inner blocks, whose own results are where the data is.
	if (isRollup(stable.value)) return "This sub-playbook's results are on its inner blocks: select the block and see Inside this sub-playbook"
	return "This block returned no data"
})

function openTable(key: string) {
	field.value = key
	tab.value = "table"
}

// Clearing first makes Find apply again after the analyst changed the search in the JSON tab.
async function findHidden() {
	tab.value = "json"
	jsonQuery.value = ""
	await nextTick()
	jsonQuery.value = "⟨U+"
}
</script>

<style scoped lang="scss">
.rv {
	display: flex;
	flex-direction: column;
	gap: 8px;
	min-width: 0;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-left: 3px solid var(--rb-line);
	border-radius: 8px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 12px;
	&.tone-success {
		border-left-color: var(--success-color);
	}
	&.tone-error {
		border-left-color: var(--error-color);
	}
	&.tone-warning {
		border-left-color: var(--warning-color);
	}
	&.tone-info,
	&.tone-primary {
		border-left-color: var(--info-color);
	}
	&.rv-full-body {
		border: none;
		padding: 0;
	}
}
.rv-head,
.rv-times {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 10px;
	min-width: 0;
}
.rv-name {
	min-width: 0;
	font-size: 13px;
	font-weight: 600;
}
.rv-open {
	margin-left: auto;
}
.rv-status {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 1px 8px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
}
.chip-primary {
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
}
.chip-success {
	color: var(--rb-ink-success);
	background: color-mix(in srgb, var(--success-color) var(--rb-tint), transparent);
}
.chip-warning {
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
}
.chip-error {
	color: var(--rb-ink-error);
	background: color-mix(in srgb, var(--error-color) var(--rb-tint), transparent);
}
.chip-info {
	color: var(--rb-ink-info);
	background: color-mix(in srgb, var(--info-color) var(--rb-tint), transparent);
}
.chip-muted {
	color: var(--rb-fg-2);
	background: var(--rb-sunken);
}
.rv-meta {
	font-size: 12px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rv-num {
	font-family: var(--rb-mono);
	font-variant-numeric: tabular-nums;
}
.rv-inputs {
	min-width: 0;
	padding: 6px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-sunken);
}
.rv-inputs-title {
	margin: 0 0 4px;
	font-size: 11px;
	font-weight: 700;
	color: var(--rb-fg-2);
}
.rv-inputs-list {
	display: flex;
	flex-direction: column;
	gap: 5px;
	margin: 0;
}
.rv-input {
	display: grid;
	grid-template-columns: minmax(0, max-content) minmax(0, 1fr);
	gap: 2px 10px;
	min-width: 0;
}
.rv-input-name {
	min-width: 0;
	font-family: var(--rb-mono);
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rv-input-body {
	display: flex;
	flex-direction: column;
	gap: 2px;
	margin: 0;
	min-width: 0;
}
.rv-input-value {
	font-family: var(--rb-mono);
	color: var(--rb-fg);
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.rv-input-cut {
	font-size: 11px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rv-input-tags {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
	min-width: 0;
}
.rv-input-src,
.rv-input-untrusted,
.rv-input-opt,
.rv-input-default {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	max-width: 100%;
	padding: 0 7px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	overflow-wrap: anywhere;
}
.rv-input-src {
	color: var(--rb-fg-2);
	background: var(--rb-surface);
	border: 1px solid var(--rb-line);
}
.rv-input-untrusted {
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
	border: 1px solid var(--warning-color);
}
.rv-input-opt {
	color: var(--rb-ink-primary);
	background: var(--rb-surface);
	border: 1px solid var(--rb-line);
}
.rv-input-default {
	color: var(--rb-ink-info);
	background: color-mix(in srgb, var(--info-color) var(--rb-tint), transparent);
	border: 1px solid var(--info-color);
}
.rv-summary {
	margin: 0;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	line-height: 1.45;
}
.rv-reason {
	margin: 0;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	line-height: 1.45;
	span {
		color: var(--rb-fg);
	}
}
.rv-err {
	margin: 0;
	padding: 8px 10px;
	border: 1px solid color-mix(in srgb, var(--error-color) 40%, transparent);
	border-radius: 6px;
	background: color-mix(in srgb, var(--error-color) 6%, var(--rb-surface));
	color: var(--rb-ink-error);
	font-family: var(--rb-mono);
	font-size: 12px;
	line-height: 1.45;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	&.rv-err--waiting {
		border-color: color-mix(in srgb, var(--warning-color) 45%, transparent);
		background: color-mix(in srgb, var(--warning-color) 7%, var(--rb-surface));
		color: var(--rb-ink-warning);
	}
}
.rv-hidden,
.rv-cut {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	padding: 6px 8px;
	border: 1px solid var(--warning-color);
	border-radius: 6px;
	color: var(--rb-ink-warning);
	font-size: 12px;
}
.rv-cut {
	margin: 0;
	overflow-wrap: anywhere;
}
.rv-loop-stop {
	display: flex;
	flex-wrap: wrap;
	align-items: flex-start;
	gap: 6px;
	min-width: 0;
	margin: 0;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	.rv-loop-stop-t {
		min-width: 0;
		overflow-wrap: anywhere;
	}
}
.rv-status-hint {
	margin: 0;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rv-empty {
	margin: 0;
	color: var(--rb-fg-2);
}
.rv-tabs {
	min-width: 0;
}
</style>
