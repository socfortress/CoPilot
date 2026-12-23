<template>
	<div class="rv" :class="[`tone-${status.tone}`, { 'rv-full-body': full, 'rv--pane': pane }]">
		<!-- on its own (the expanded run, the full view): the block's name, status and time. In the right pane the block's
		     header is the pane's (DataPanel), so none is drawn here -->
		<div v-if="!pane" class="rv-head">
			<span class="rv-name"><Breakable :text="label" mono /></span>
			<span class="rbc-tag rv-status" :class="[TAG_TONE[status.tone], `chip-${status.tone}`]">
				<Icon :name="status.icon" :size="12" />
				<span>{{ status.word }}</span>
			</span>
			<span v-if="duration" class="rv-meta rv-num">{{ duration }}</span>
		</div>

		<!-- one row of views: a view the block has nothing for is not listed; the commands of the view on screen at its end -->
		<div class="rbc-tabs rbc-tabs--sm rv-tabs" role="tablist" aria-label="Show for this block">
			<button
				v-for="t in tabs"
				:id="`${uid}-tab-${t.key}`"
				:key="t.key"
				type="button"
				role="tab"
				class="rbc-tab"
				:aria-selected="shown === t.key ? 'true' : 'false'"
				:aria-controls="`${uid}-panel-${t.key}`"
				:title="t.title"
				:data-testid="`data-block-tab-${t.key}`"
				@click="tab = t.key"
			>
				{{ t.label }}
			</button>
			<span class="rbc-x" />
			<span class="rv-tools">
				<!-- in the right pane the table's own tools stay closed until asked, so its rows start right under the views -->
				<button
					v-if="pane && shown === 'table'"
					type="button"
					class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i"
					:class="{ 'rbc-btn--on': tableTools }"
					title="Table tools: columns, search, wrap, copy"
					aria-label="Table tools: columns, search, wrap, copy"
					:aria-expanded="tableTools ? 'true' : 'false'"
					data-test="rv-table-tools"
					@click="tableTools = !tableTools"
				>
					<Icon name="carbon:settings-adjust" :size="14" />
				</button>
				<button
					v-if="shown === 'table'"
					type="button"
					class="rbc-btn rbc-btn--q rbc-btn--s"
					title="Download the rows shown as CSV"
					aria-label="Download the rows shown as CSV"
					data-test="rv-csv"
					@click="tableEl?.downloadAs('csv')"
				>
					<Icon name="carbon:download" :size="13" />
					CSV
				</button>
				<button
					v-if="!full && !pane"
					type="button"
					class="rbc-btn rbc-btn--q rbc-btn--s rv-open"
					title="Open full view"
					data-test="rv-open-full"
					@click="fullOpen = true"
				>
					<Icon name="carbon:launch" :size="13" />
					Open full view
				</button>
			</span>
		</div>

		<div class="rv-body">
			<!-- what a reader of the data must know whatever the view: the result was cut, a value hides characters -->
			<div v-if="hasNotes" v-show="isDataTab" class="rv-notes">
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
					<button type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" @click="findHidden">Find</button>
				</div>
			</div>

			<!-- Summary: what the block says of its run (status hint, times, its summary, a reason or an error), then its output's
			     top-level keys -->
			<div v-show="shown === 'summary'" :id="`${uid}-panel-summary`" class="rv-panel rv-panel--pad" role="tabpanel" :aria-labelledby="`${uid}-tab-summary`">
				<slot name="summary-top" />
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

				<JsonTree v-if="hasData" variant="summary" :data :label :table-keys :truncation :datastore-entries @open-table="openTable" />
				<p v-else-if="!stable?.error" class="rv-empty">{{ emptyText }}</p>
				<p v-if="untrustedOutput" class="rv-note" role="note" data-test="rv-untrusted-note">
					<Icon name="carbon:information" :size="14" />
					<span>{{ UNTRUSTED_OUTPUT_NOTE }}</span>
				</p>
			</div>

			<!-- Table: the lists of the output as rows (kept mounted once opened, so sorting, widths and search survive a switch) -->
			<div
				v-if="lists.length && visited.has('table')"
				v-show="shown === 'table'"
				:id="`${uid}-panel-table`"
				class="rv-panel"
				role="tabpanel"
				:aria-labelledby="`${uid}-tab-table`"
			>
				<ResultTable
					ref="tableEl"
					v-model:field="field"
					:data
					:fields="lists"
					:label
					:node-id
					:datastore-entries
					:tools="!pane || tableTools"
					:frame-height="full ? 'calc(88vh - 280px)' : '60vh'"
				/>
				<p v-if="stable?.summary || untrustedOutput" class="rv-note rv-note--gutter" role="note">
					<Icon name="carbon:information" :size="14" />
					<span>
						<template v-if="stable?.summary">{{ visibleText(noteSentence(stable.summary)) }}{{ " " }}</template>
						<template v-if="untrustedOutput">{{ UNTRUSTED_OUTPUT_NOTE }}</template>
					</span>
				</p>
			</div>

			<!-- JSON: the whole output as a tree -->
			<div
				v-if="hasData && visited.has('json')"
				v-show="shown === 'json'"
				:id="`${uid}-panel-json`"
				class="rv-panel rv-panel--pad"
				role="tabpanel"
				:aria-labelledby="`${uid}-tab-json`"
			>
				<JsonTree
					variant="json"
					:data
					:label
					:query="jsonQuery"
					:datastore-entries
					:no-copy-all="pane"
					:file-name="exportFileName(label, nodeId, 'json')"
				/>
			</div>

			<!-- Inputs. R21: what the block ran with (redacted and capped by the server) and where each value came from; an
			     older run records none, and the tab is not listed -->
			<section
				v-if="inputRows.length"
				v-show="shown === 'inputs'"
				:id="`${uid}-panel-inputs`"
				class="rv-panel rv-panel--pad rv-inputs"
				role="tabpanel"
				aria-label="Inputs"
			>
				<h4 class="rbc-lb rv-inputs-title">Inputs the block ran with</h4>
				<dl class="rv-inputs-list">
					<div v-for="row in inputRows" :key="row.name" class="rv-input">
						<dt class="rv-input-name">{{ visibleText(row.name) }}</dt>
						<dd class="rv-input-body">
							<span class="rv-input-value">{{ visibleText(row.value) }}</span>
							<span v-if="row.cut" class="rv-input-cut">{{ row.cut }}</span>
							<span class="rv-input-tags">
								<span v-if="row.chip" class="rbc-tag rv-input-src" :class="row.kind ? `src-${row.kind}` : ''">{{ visibleText(row.chip) }}</span>
								<span v-if="row.untrusted" class="rbc-tag rbc-tag--warn rv-input-untrusted">
									<Icon name="carbon:warning-alt-filled" :size="11" />
									untrusted
								</span>
								<span v-if="row.optional" class="rbc-tag rbc-tag--pri rv-input-opt" data-test="rv-input-optional">{{ OPTIONAL_RUN_TAG }}</span>
								<span v-if="row.defaultUsed" class="rbc-tag rbc-tag--info rv-input-default" data-test="rv-input-default-used">{{ DEFAULT_USED_TEXT }}</span>
							</span>
						</dd>
					</div>
				</dl>
			</section>

			<!-- the host's own views (the right pane's Log): drawn by the host, in its slot -->
			<template v-for="t in extraTabs" :key="t.key">
				<div
					v-if="shown === t.key"
					:id="`${uid}-panel-${t.key}`"
					class="rv-panel rv-panel--host"
					role="tabpanel"
					:aria-labelledby="`${uid}-tab-${t.key}`"
				>
					<slot :name="t.key" />
				</div>
			</template>
		</div>

		<!-- the right pane's footer: who the block ran as and for how long (what the run records), the full view and the whole result's Copy -->
		<div v-if="pane" class="rbc-pf rv-foot">
			<span class="rbc-x rbc-mu rbc-t12 rv-ran" data-test="rv-ran">{{ ranLine }}</span>
			<span class="rv-copied" role="status" aria-live="polite">{{ copyNote }}</span>
			<!-- the whole result in a window: here in the pane, so the views' row keeps the room for its tabs -->
			<button
				type="button"
				class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rv-open"
				title="Open full view"
				aria-label="Open full view"
				data-test="rv-open-full"
				@click="fullOpen = true"
			>
				<Icon name="carbon:launch" :size="13" />
			</button>
			<button
				type="button"
				class="rbc-btn rbc-btn--q rbc-btn--s"
				:disabled="!hasData"
				:title="hasData ? 'Copy the whole result as JSON' : 'This block has no data to copy'"
				data-test="rv-copy"
				@click="copyResult"
			>
				<Icon name="carbon:copy" :size="13" />
				Copy
			</button>
		</div>

		<n-modal
			v-if="!full"
			v-model:show="fullOpen"
			preset="card"
			class="rb-scope rv-modal"
			title="Block result"
			:style="MODAL_STYLE"
			:content-style="MODAL_CONTENT_STYLE"
		>
			<ResultViewer full :result="stable" :node-id :label :block-labels :node-type :untrusted :initial-tab="coreTab" :initial-field="field" />
		</n-modal>
	</div>
</template>

<script setup lang="ts">
import type { Tone } from "./blockView"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { useClipboard } from "@vueuse/core"
import { NModal } from "naive-ui"
import { computed, nextTick, reactive, ref, shallowRef, toRaw, useId, useTemplateRef, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { clockText, durationText, isDryRunResult, isoMs, nodeDurationPrecision, resultStatusView } from "./blockView"
import Breakable from "./Breakable.vue"
import { decisionReasonOf, REASON_LABEL } from "./decisionReason"
import JsonTree from "./JsonTree.vue"
import { loopStopView } from "./loopStop"
import { durationMsOf, inputRowsOf } from "./nodeIo"
import { DEFAULT_USED_TEXT, OPTIONAL_RUN_TAG } from "./optionalBindings"
import { isPromptData, PROMPT_EXPIRED_EMPTY } from "./promptExpiry"
import { exportFileName } from "./resultExport"
import { formatCount, hiddenCount, listFields, noteSentence, pretty, resultCutDetails, resultCutOf, sameResult, truncationNote } from "./resultShape"
import ResultTable from "./ResultTable.vue"
import { isShuffleDatastoreType, isShuffleType, RESULT_CUT_BY_COPILOT, RESULT_CUT_BY_COPILOT_HINT, shuffleResultCut } from "./shuffle"
import { isShuffleStoppedAtInput, isShuffleWaiting } from "./shuffleWaiting"
import StatusChip from "./StatusChip.vue"
import { isRollup } from "./subplaybookRuns"
import { visibleText } from "./untrustedText"
import "./tokens.scss"
import "./console.scss"

type ViewerResult = Partial<PlaybookNodeRun> & { status: string }
/** The viewer's own views. A host may add its own after them (`extraTabs`: the right pane's Log). */
type Tab = "summary" | "table" | "json" | "inputs"
interface TabView {
	key: string
	label: string
	title?: string
}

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
		/**
		 * In the right pane: the block's header is the pane's own, the views fill the pane between their tab row and a
		 * footer (who the block ran as, Copy), and nothing is boxed.
		 */
		pane?: boolean
		/** The view on screen, when the host keeps it (v-model:tab); else the viewer keeps its own, from `initialTab`. */
		tab?: string | null
		/** Views the host adds after the viewer's own, each drawn by the host in the slot named by its key. */
		extraTabs?: TabView[]
		/** Who the block ran as (the run's launcher, or a change's approver), for the pane's footer. */
		ranAs?: string | null
		/** The block's output is untrusted (blockView taintOf): said under the data. */
		untrusted?: boolean
	}>(),
	{
		full: false,
		initialTab: "summary",
		initialField: null,
		blockLabels: () => ({}),
		nodeType: null,
		shuffleSummaryShown: false,
		pane: false,
		tab: null,
		extraTabs: () => [],
		ranAs: null,
		untrusted: false
	}
)
const emit = defineEmits<{ (e: "update:tab", tab: string): void }>()

/** The Console tag's tone class for a status tone (muted: the plain tag). */
const TAG_TONE: Readonly<Record<Tone, string>> = {
	success: "rbc-tag--ok",
	warning: "rbc-tag--warn",
	error: "rbc-tag--err",
	info: "rbc-tag--info",
	primary: "rbc-tag--pri",
	muted: ""
}
/** Said under a block's data when its output is untrusted (D03 taint): how the builder and a run treat it. */
const UNTRUSTED_OUTPUT_NOTE =
	"Untrusted data: shown as text only, and a run never puts it in a command's text or uses it to pick a target."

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

const tab = ref<string>(props.tab ?? props.initialTab)
const field = ref<string | null>(props.initialField)
const jsonQuery = ref("")
const fullOpen = ref(false)
/** The right pane's table tools (columns, search, wrap, copies): closed until asked. */
const tableTools = ref(false)
const uid = useId()
const tableEl = useTemplateRef<{ downloadAs: (kind: "csv" | "json") => void }>("tableEl")

// R21: read from the live result (not `stable`, whose change test ignores them): the inputs a block ran with and its
// server-measured duration. Both absent on an older run.
const inputRows = computed(() => inputRowsOf(props.result, props.blockLabels))

/** The views this block has something for, in the board's order; a host's own after them. In the pane the Table tab reads "Table": its counts are the table's caption. */
const tabs = computed<TabView[]>(() => {
	const out: TabView[] = [{ key: "summary", label: "Summary" }]
	if (lists.value.length) out.push(props.pane ? { key: "table", label: "Table", title: tableTabLabel.value } : { key: "table", label: tableTabLabel.value })
	if (hasData.value) out.push({ key: "json", label: "JSON" })
	if (inputRows.value.length) out.push({ key: "inputs", label: "Inputs" })
	return [...out, ...props.extraTabs]
})
/** The view on screen: the one asked for while the block has it, else the Summary. */
const shown = computed(() => (tabs.value.some(t => t.key === tab.value) ? tab.value : "summary"))
/** The viewer's own view to open the full view on (a host's view has no place there). */
const coreTab = computed<Tab>(() => (shown.value === "table" || shown.value === "json" || shown.value === "inputs" ? shown.value : "summary"))
/** Statuses of a block that ran (not one that waits, was skipped or refused): only then is its data its output. */
const RAN_STATUSES = new Set(["ok", "empty", "error"])
/**
 * The data on screen is the output of a block whose output is untrusted: said under it. A waiting block's data is its
 * own pending inputs, and a dry run fetched nothing.
 */
const untrustedOutput = computed(
	() => props.untrusted && hasData.value && RAN_STATUSES.has(stable.value?.status ?? "") && !isDryRunResult(props.result ?? stable.value)
)
/** Views that show the block's data: the notes about that data (cut, hidden characters) sit above them. */
const isDataTab = computed(() => shown.value === "summary" || shown.value === "table" || shown.value === "json")
const hasNotes = computed(() => !!shuffleCut.value || !!resultCut.value || resultCutMore.value.length > 0 || hidden.value > 0)
// Table and JSON mount when first opened, then stay (their sorting, widths, expansions and search survive a switch)
const visited = reactive(new Set<string>())
watch(shown, v => visited.add(v), { immediate: true })
watch(
	() => props.tab,
	v => {
		if (v && v !== tab.value) tab.value = v
	}
)
watch(tab, v => emit("update:tab", v))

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

// --- the pane's footer ---------------------------------------------------------------------------------------
/** "Ran as ana · 12 s" for a block that ran; a dry run ran nothing and says so; a block that didn't run says nothing. */
const ranLine = computed(() => {
	const r = stable.value
	if (!r) return ""
	if (isDryRunResult(props.result ?? r)) return "Dry run: nothing ran"
	if (!RAN_STATUSES.has(r.status)) return ""
	const time = took.value || (duration.value === "running" ? "" : duration.value)
	const who = props.ranAs ? `Ran as ${visibleText(props.ranAs)}` : ""
	if (who) return time ? `${who} · ${time}` : who
	return time ? `Took ${time}` : ""
})
const { copy } = useClipboard({ legacy: true })
const copyNote = ref("")
let copyTimer: ReturnType<typeof setTimeout> | null = null
async function copyResult() {
	if (!hasData.value) return
	try {
		await copy(pretty(toRaw(data.value)))
		copyNote.value = "Copied the whole result"
	} catch {
		copyNote.value = "Couldn't copy: use Download .json in the JSON view"
	}
	if (copyTimer) clearTimeout(copyTimer)
	copyTimer = setTimeout(() => {
		copyNote.value = ""
	}, 2500)
}
</script>

<style scoped lang="scss">
/* On its own (the expanded run, the full view) the viewer is a card; in the right pane it fills the pane. */
.rv {
	display: flex;
	flex-direction: column;
	min-width: 0;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
	background: var(--rb-pane);
	color: var(--rb-fg);
	font-size: 12px;
	&.rv-full-body {
		border: none;
		border-radius: 0;
		background: none;
	}
	&.rv--pane {
		flex: 1 1 auto;
		min-height: 0;
		border: none;
		border-radius: 0;
		background: none;
	}
}
.rv-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 10px;
	min-width: 0;
	padding: 10px 12px 2px;
}
.rv-full-body > .rv-head {
	padding: 0 0 2px;
}
.rv-times {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 12px;
	min-width: 0;
}
.rv-name {
	min-width: 0;
	font-size: 13px;
	font-weight: 600;
}
.rv-tabs {
	min-width: 0;
}
/* five views and the table's two commands on one row, down to the pane's 340px */
.rv--pane > .rv-tabs {
	column-gap: 10px;
}
.rv-tools {
	display: inline-flex;
	align-items: center;
	gap: 2px;
	margin-right: -6px;
}
.rv-full-body > .rv-tabs {
	padding: 0;
}
.rv-body {
	display: flex;
	flex-direction: column;
	min-width: 0;
}
.rv--pane > .rv-body {
	flex: 1 1 auto;
	min-height: 0;
	overflow-y: auto;
	scrollbar-width: thin;
	scrollbar-color: var(--rb-line) transparent;
}
.rv-notes {
	display: flex;
	flex-direction: column;
	gap: 8px;
	padding: 12px 12px 0;
}
.rv-panel {
	min-width: 0;
}
.rv-panel--pad {
	display: flex;
	flex-direction: column;
	gap: 10px;
	padding: 12px;
}
.rv-full-body .rv-panel--pad,
.rv-full-body .rv-notes {
	padding-left: 0;
	padding-right: 0;
}
/* a host's view (the pane's Log) lays itself out: it gets the room that is left */
.rv-panel--host {
	flex: 1 1 auto;
	min-height: 0;
	display: flex;
	flex-direction: column;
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
.rv-inputs-title {
	margin: 0;
}
.rv-inputs-list {
	display: flex;
	flex-direction: column;
	margin: 0;
}
.rv-input {
	display: flex;
	flex-direction: column;
	gap: 3px;
	min-width: 0;
	padding: 8px 0;
	border-bottom: 1px solid var(--rb-hair);
	&:first-child {
		padding-top: 0;
	}
	&:last-child {
		border-bottom: 0;
		padding-bottom: 0;
	}
}
.rv-input-name {
	min-width: 0;
	font-size: 12px;
	font-weight: 400;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rv-input-body {
	display: flex;
	flex-direction: column;
	gap: 4px;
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
	.rbc-tag {
		flex: 0 1 auto;
		max-width: 100%;
		overflow-wrap: anywhere;
	}
}
.rv-summary {
	margin: 0;
	font-size: 13px;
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
	padding: 9px 10px;
	border: 1px solid color-mix(in srgb, var(--error-color) 32%, transparent);
	border-radius: var(--rb-r);
	background: color-mix(in srgb, var(--error-color) 9%, transparent);
	color: var(--rb-ink-error);
	font-family: var(--rb-mono);
	font-size: 12px;
	line-height: 1.45;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	&.rv-err--waiting {
		border-color: color-mix(in srgb, var(--warning-color) 32%, transparent);
		background: color-mix(in srgb, var(--warning-color) 9%, transparent);
		color: var(--rb-ink-warning);
	}
}
.rv-hidden,
.rv-cut {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 8px;
	padding: 9px 10px;
	border: 1px solid color-mix(in srgb, var(--warning-color) 32%, transparent);
	border-radius: var(--rb-r);
	background: color-mix(in srgb, var(--warning-color) 9%, transparent);
	color: var(--rb-ink-warning);
	font-size: 12px;
	line-height: 1.4;
	> span {
		flex: 1 1 180px;
		min-width: 0;
	}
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
	font-size: 13px;
	color: var(--rb-fg-2);
}
/* the line under the data (the board's note): an info glyph and a muted sentence */
.rv-note {
	display: flex;
	align-items: flex-start;
	gap: 8px;
	margin: 0;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	> :first-child {
		flex: none;
		margin-top: 2px;
		color: var(--rb-fg-3);
	}
	> span {
		min-width: 0;
	}
}
.rv-note--gutter {
	padding: 4px 12px 12px;
}
.rv-full-body .rv-note--gutter {
	padding-left: 0;
	padding-right: 0;
}
.rv-foot {
	.rv-ran {
		overflow-wrap: anywhere;
	}
	.rv-copied {
		font-size: 11px;
		color: var(--rb-fg-3);
		&:empty {
			display: none;
		}
	}
}
</style>
