<template>
	<div class="rb-dbg" :class="`rb-dbg--${variant}`">
		<!-- the Run pane's half: what the run acts on (the pane's own slots), the commands, then the timeline -->
		<template v-if="variant === 'run'">
			<div class="rbc-pb rb-dbg-top">
				<slot name="runs-on" />
				<!-- the alert the next run acts on: part of the run inputs editor ("Change"); it stays in view while a
				     number is typed but not loaded, since that is what holds Launch and Dry run -->
				<div v-show="alertFieldShown" class="rbc-fld rb-dbg-field rb-dbg-test">
					<label class="rbc-lb rb-dbg-lbl" :for="TEST_ALERT_INPUT_ID">Run on alert #</label>
					<div class="rb-dbg-test-row">
						<n-input-number
							v-model:value="testAlert"
							size="small"
							class="rb-dbg-test-id"
							:show-button="false"
							:min="1"
							placeholder="alert id"
							:input-props="{ id: TEST_ALERT_INPUT_ID }"
						/>
						<button type="button" class="rbc-btn rbc-btn--ter" data-test="load-alert" :disabled="!testAlert || isAlertLoading" @click="onLoadTest">
							Load
						</button>
						<!-- RB-3: the builder stops acting on the loaded alert (its id, customer lock and pre-filled inputs go) -->
						<button v-if="launchedAlertId" type="button" class="rbc-btn rbc-btn--q" data-test="clear-alert" @click="onClearAlert">
							Clear alert
						</button>
					</div>
				</div>
				<!-- RB-3: why Launch and Dry run are off (a load in flight, or a number typed but not loaded): a polite live
				     region tied to the two buttons -->
				<div role="status" aria-live="polite" class="rb-dbg-test-status">
					<p v-if="isAlertLoading" :id="LOADING_NOTE_ID" class="rb-dbg-note" data-test="test-alert-loading">
						Loading
						<template v-if="loadingAlert">alert #{{ loadingAlert }}</template>
						<template v-else>the alert</template>. Run and Dry run wait for it.
					</p>
					<p v-else-if="typedDiffers" :id="HINT_ID" class="rb-dbg-note rb-dbg-warn" data-test="test-alert-hint">
						Load this alert first: Run and Dry run use
						<template v-if="launchedAlertId">alert #{{ launchedAlertId }}</template>
						<template v-else>no alert</template>
					</p>
				</div>
				<slot name="inputs" />
				<!-- RB-28D: the open run can no longer be read by this analyst (its read answered 404) -->
				<RunUnavailableNotice v-if="runId" compact data-test="dbg-run-unavailable" />
				<!-- how the open run was launched and what it writes to, above the commands -->
				<div v-if="runId" class="rb-dbg-dest">
					<span v-if="isDryRun" class="rbc-tag rbc-tag--info rb-dbg-tag">Dry run</span>
					<span v-if="isSimulated" class="rbc-tag rbc-tag--warn rb-dbg-tag rb-dbg-tag--sim">Simulated</span>
					<span v-if="isSimulatedLive" class="rbc-tag rbc-tag--err rb-dbg-tag rb-dbg-tag--sim-live">Launched simulated · a change may have run live</span>
					<span v-if="runStatus?.status === 'interrupted'" class="rbc-tag rbc-tag--warn rb-dbg-tag rb-dbg-tag--sim">{{ interruptedTag }}</span>
					<span v-else-if="runStatus?.status === 'cancelled'" class="rbc-tag rb-dbg-tag rb-dbg-tag--muted">{{ RUN_STATUS_VIEW.cancelled.word }}</span>
					<!-- RB-5 / RB-6: a failed run, or one stopped by a changed endpoint mode: its status (icon + word); the reason is in the timeline -->
					<StatusChip v-else-if="endNotice" :view="endNotice.view" data-test="run-end-tag" />
					<span class="rb-dbg-dest-t">Write-backs act on {{ runTargetLine }}</span>
				</div>
				<div v-if="replayRunId" class="rb-dbg-replay">
					<Icon name="carbon:time" :size="14" class="rb-dbg-replay-i" />
					<span class="rb-dbg-replay-t">
						Viewing run <code class="rb-dbg-replay-id"><Breakable :text="replayRunId" /></code>
						<template v-if="replayFromLabel"> from {{ replayFromLabel }}</template>
					</span>
					<button type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" @click="editAsNewPlaybook">Edit as new playbook</button>
				</div>
				<p v-if="replayRunId && !replayWiring" class="rb-dbg-note rb-dbg-warn">
					This run's wiring wasn't recorded — its blocks are shown without their edges.
				</p>
				<div class="rb-dbg-cmds">
					<!-- D33: only when the server says this analyst may cancel the open run (R17 can_cancel) -->
					<button
						v-if="canCancelRun"
						type="button"
						class="rbc-btn rbc-btn--err rbc-btn--wide"
						data-test="cancel-run"
						:disabled="!!deciding"
						@click="cancelRun"
					>
						<Icon name="carbon:close-outline" :size="15" />
						Cancel run
					</button>
					<button
						type="button"
						class="rbc-btn"
						:class="{ 'rbc-btn--wide': !canCancelRun }"
						data-test="dry-run"
						:disabled="!nodesCount || launchBlocked || isRunning"
						:aria-describedby="launchNoteId"
						:title="runId ? launchHelp : undefined"
						@click="onDryRun"
					>
						<Icon v-if="!canCancelRun" name="carbon:play-outline" :size="15" />
						Dry run
					</button>
					<button
						type="button"
						class="rbc-btn rbc-btn--pri rb-dbg-run-btn"
						:class="{ 'rbc-btn--wide': !canCancelRun }"
						data-test="run"
						:disabled="!nodesCount || launchBlocked || isRunning"
						:aria-describedby="launchNoteId"
						:title="runId ? launchHelp : undefined"
						@click="onRun"
					>
						<Icon v-if="!canCancelRun" name="carbon:play-filled-alt" :size="15" />
						Launch
					</button>
				</div>
				<!-- what the two commands do, and where the next run writes: said in full before a run; while a run is
				     open the timeline needs the room, so it is each command's tooltip -->
				<p v-if="!runId" class="rb-dbg-note rb-dbg-help" data-test="launch-help">{{ launchHelp }}</p>
			</div>

			<!-- how the run was launched (Simulated) is said once, above the commands -->
			<RunTimeline
				v-if="runNodes.length"
				:nodes="runNodes"
				:labels="nodeLabels"
				:type-labels
				:selected-id
				:focus-id="innerFocus"
				:sentences
				:end-notice
				@select="selectLogBlock"
			>
				<template #after="{ nodeId }"><slot name="row-after" :node-id /></template>
			</RunTimeline>
			<template v-else>
				<div class="rbc-row rbc-row--head"><span class="rbc-lb rbc-x">Timeline</span></div>
				<div class="rb-dbg-tl-empty" data-test="timeline-empty">
					<Icon name="carbon:time" :size="22" />
					<p v-if="runId">No block of this run has run yet. Each block appears here as it runs, with approvals and questions in line.</p>
					<p v-else>Nothing has run yet. Each block appears here as it runs, with approvals and questions in line.</p>
				</div>
			</template>
		</template>

		<!-- the all-in-one debugger's controls (the run row, Recent runs, the alert to test against, Dry run and Run) -->
		<template v-else-if="variant === 'debugger'">
			<div v-if="runId" class="rb-dbg-run">
				<span class="rb-dbg-run-k">Run</span>
				<code class="rb-dbg-run-v"><Breakable :text="runId" /></code>
				<button type="button" class="rb-dbg-text" @click="copyRunId">Copy</button>
				<!-- D33: only when the server says this analyst may cancel the open run (R17 can_cancel) -->
				<button v-if="canCancelRun" type="button" class="rb-dbg-text rb-dbg-cancel" :disabled="!!deciding" @click="cancelRun">Cancel run</button>
			</div>
			<!-- RB-28D: the open run can no longer be read by this analyst (its read answered 404) -->
			<RunUnavailableNotice v-if="runId" compact data-test="dbg-run-unavailable" />

			<div v-if="runId" class="rb-dbg-dest">
				<span v-if="isDryRun" class="rb-dbg-tag">Dry run</span>
				<span v-if="isSimulated" class="rb-dbg-tag rb-dbg-tag--sim">Simulated</span>
				<span v-if="isSimulatedLive" class="rb-dbg-tag rb-dbg-tag--sim-live">Launched simulated · a change may have run live</span>
				<span v-if="runStatus?.status === 'interrupted'" class="rb-dbg-tag rb-dbg-tag--sim">{{ interruptedTag }}</span>
				<span v-else-if="runStatus?.status === 'cancelled'" class="rb-dbg-tag rb-dbg-tag--muted">{{ RUN_STATUS_VIEW.cancelled.word }}</span>
				<!-- RB-5 / RB-6: a failed run, or one stopped by a changed endpoint mode: its status (icon + word); the reason is in the timeline -->
				<StatusChip v-else-if="endNotice" :view="endNotice.view" data-test="run-end-tag" />
				<span class="rb-dbg-dest-t">Write-backs act on {{ runTargetLine }}</span>
			</div>

			<div v-if="replayRunId" class="rb-dbg-replay">
				<Icon name="carbon:time" :size="14" class="rb-dbg-replay-i" />
				<span class="rb-dbg-replay-t">
					Viewing run <code class="rb-dbg-replay-id"><Breakable :text="replayRunId" /></code>
					<template v-if="replayFromLabel"> from {{ replayFromLabel }}</template>
				</span>
				<button type="button" class="rb-dbg-text" @click="editAsNewPlaybook">Edit as new playbook</button>
			</div>
			<p v-if="replayRunId && !replayWiring" class="rb-dbg-note rb-dbg-warn">
				This run's wiring wasn't recorded — its blocks are shown without their edges.
			</p>

			<div class="rb-dbg-field">
				<label :id="RECENT_LABEL_ID" class="rb-dbg-lbl">Recent runs</label>
				<!-- DE-9: a label is name · status · facts · time · run id: the options wrap (WIDE_SELECT), never an ellipsis -->
				<n-select
					v-select-label="{ labelledby: RECENT_LABEL_ID, expanded: recentOpen }"
					v-bind="WIDE_SELECT"
					size="small"
					class="rb-dbg-select"
					data-test="recent-runs-select"
					:options="recentOptions"
					:value="null"
					:loading="recentLoading || !!historyState?.loading"
					placeholder="Reopen a past run"
					@update:value="onPickRecent"
					@update:show="recentOpen = $event"
				/>
				<!-- RB-18D: a failed read says so (Retry); older runs are appended to the menu on request -->
				<RunHistoryMore
					:state="historyState"
					:count="history.length"
					where="the Recent runs menu"
					@retry="loadHistory()"
					@older="loadOlderHistory?.()"
				/>
			</div>

			<div class="rb-dbg-field rb-dbg-test">
				<label class="rb-dbg-lbl" :for="TEST_ALERT_INPUT_ID">Test against alert #</label>
				<div class="rb-dbg-test-row">
					<n-input-number
						v-model:value="testAlert"
						size="small"
						class="rb-dbg-test-id"
						:show-button="false"
						:min="1"
						placeholder="alert id"
						:input-props="{ id: TEST_ALERT_INPUT_ID }"
					/>
					<button type="button" class="rb-dbg-text" data-test="load-alert" :disabled="!testAlert || isAlertLoading" @click="onLoadTest">
						Load
					</button>
					<button v-if="launchedAlertId" type="button" class="rb-dbg-text" data-test="clear-alert" @click="onClearAlert">
						Clear alert
					</button>
					<button
						type="button"
						class="rb-dbg-text"
						data-test="dry-run"
						:disabled="!nodesCount || launchBlocked || isRunning"
						:aria-describedby="launchNoteId"
						@click="onDryRun"
					>
						Dry run
					</button>
					<button
						type="button"
						class="rb-dbg-text rb-dbg-run-btn"
						data-test="run"
						:disabled="!nodesCount || launchBlocked || isRunning"
						:aria-describedby="launchNoteId"
						@click="onRun"
					>
						Run
					</button>
				</div>
				<!-- RB-3: Run and Dry run launch against the loaded alert only, never a number typed but not loaded. A load in
				flight is said first (the typed id differs from the loaded one until it answers). A polite live region, tied to
				the two buttons, so a screen reader hears why they are off. -->
				<div role="status" aria-live="polite" class="rb-dbg-test-status">
					<p v-if="isAlertLoading" :id="LOADING_NOTE_ID" class="rb-dbg-note" data-test="test-alert-loading">
						Loading
						<template v-if="loadingAlert">alert #{{ loadingAlert }}</template>
						<template v-else>the alert</template>. Run and Dry run wait for it.
					</p>
					<p v-else-if="typedDiffers" :id="HINT_ID" class="rb-dbg-note rb-dbg-warn" data-test="test-alert-hint">
						Load this alert first: Run and Dry run use
						<template v-if="launchedAlertId">alert #{{ launchedAlertId }}</template>
						<template v-else>no alert</template>
					</p>
				</div>
			</div>
			<p class="rb-dbg-note">Run keeps every gate (approval, scope, customer, host). Write-backs land on {{ launchTargetLine }}.</p>

			<RunTimeline
				v-if="runNodes.length"
				:nodes="runNodes"
				:labels="nodeLabels"
				:type-labels
				:selected-id
				:focus-id="innerFocus"
				:simulated="isSimulated"
				:simulated-live="isSimulatedLive"
				:sentences
				:end-notice
				@select="selectLogBlock"
			>
				<template #after="{ nodeId }"><slot name="row-after" :node-id /></template>
			</RunTimeline>
		</template>

		<div v-if="hasLog" class="rb-log-wrap">
			<div class="rbc-pb rb-log-bar">
				<!-- the run this log is of, with its id whole (Copy id) and how it was launched -->
				<div v-if="variant === 'runlog' && runId" class="rb-log-run" data-test="log-run">
					<span class="rbc-lb">Run</span>
					<code class="rb-log-run-id"><Breakable :text="runId" mono /></code>
					<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s" data-test="log-copy-id" @click="copyRunId">
						<Icon name="carbon:copy" :size="13" />
						Copy id
					</button>
				</div>
				<div v-if="variant === 'runlog' && runId && (isDryRun || isSimulated || isSimulatedLive)" class="rb-log-mode" data-test="log-run-mode">
					<span v-if="isDryRun" class="rbc-tag rbc-tag--info">Dry run</span>
					<span v-if="isSimulated" class="rbc-tag rbc-tag--warn">Simulated</span>
					<span v-if="isSimulatedLive" class="rbc-tag rbc-tag--err">Launched simulated · a change may have run live</span>
				</div>
				<div class="rb-log-find">
					<div v-if="variant !== 'logs'" class="rbc-seg rbc-seg--sm rb-log-filters" role="group" aria-label="Show in the log">
						<button
							v-for="f in filterTabs"
							:key="f.key"
							type="button"
							class="rbc-seg-opt rb-log-fbtn"
							:class="{ on: filter === f.key }"
							:aria-pressed="filter === f.key ? 'true' : 'false'"
							@click="filter = f.key"
						>
							{{ f.label }}<template v-if="f.key === 'problems' && problemCount"> · {{ problemCount }}</template>
						</button>
					</div>
					<label class="rbc-inp rb-log-search">
						<Icon name="carbon:search" :size="14" class="rb-log-search-i" />
						<input v-model="search" class="rb-log-si" type="text" placeholder="Search the log" aria-label="Search the log" />
					</label>
				</div>
				<div class="rb-log-tools">
					<button
						type="button"
						class="rbc-btn rbc-btn--ter rbc-btn--s"
						:class="{ 'rbc-btn--on': wrap, 'on': wrap }"
						:aria-pressed="wrap ? 'true' : 'false'"
						@click="wrap = !wrap"
					>
						Wrap
					</button>
					<button
						type="button"
						class="rbc-btn rbc-btn--ter rbc-btn--s"
						:class="{ 'rbc-btn--on': follow, 'on': follow }"
						:aria-pressed="follow ? 'true' : 'false'"
						@click="follow = !follow"
					>
						Follow
					</button>
					<span class="rbc-x" />
					<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s" :disabled="!entries.length" data-test="log-copy" @click="copyLog">
						<Icon name="carbon:copy" :size="13" />
						Copy log
					</button>
					<!-- the log as text (.log) or the whole run as JSON (run .json) -->
					<n-dropdown trigger="click" placement="bottom-end" size="small" class="rb-scope rb-wrap-menu" :options="downloadOptions" @select="onDownload">
						<button type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" :disabled="!runId && !entries.length" data-test="log-download">
							<Icon name="carbon:download" :size="13" />
							Download
						</button>
					</n-dropdown>
				</div>
			</div>

			<div v-if="!runId" class="rb-log-empty">
				<Icon name="carbon:list" :size="22" class="rb-log-empty-i" />
				<p>No run yet. Launch or dry-run the playbook to see its log.</p>
			</div>
			<div v-else ref="scrollEl" class="rb-log" :class="{ 'rb-log--nowrap': !wrap }" role="log" aria-live="off" @scroll="onScroll">
				<p v-if="!filteredEntries.length" class="rb-log-none">{{ noneText }}</p>
				<div v-for="row in filteredEntries" :key="row.key" class="rb-log-row" :class="{ sel: isSelectedEntry(row.nodeId) }">
					<div
						class="rb-log-line"
						:class="[`lv-${row.level}`, { expandable: row.canExpand, selectable: row.canExpand || !!row.nodeId }]"
						:role="row.canExpand || row.nodeId ? 'button' : undefined"
						:tabindex="row.canExpand || row.nodeId ? 0 : undefined"
						:aria-expanded="row.canExpand ? (expanded.has(row.key) ? 'true' : 'false') : undefined"
						:aria-controls="row.canExpand && expanded.has(row.key) ? `${LOG_DETAIL_PREFIX}-${row.domKey}` : undefined"
						@click="onEntryClick(row)"
						@keydown.enter.prevent="onEntryClick(row)"
						@keydown.space.prevent="onEntryClick(row)"
					>
						<!-- the entry's level; its event word says the same, so it is never a colour alone -->
						<span class="rbc-dot rb-log-dot" :class="[`lv-${row.level}`, DOT_CLASS[row.level] ?? 'rbc-dot--off']" />
						<span class="rb-log-main">
							<span class="rb-log-head">
								<span class="rb-log-time" :title="row.time">{{ row.clock }}</span>
								<span class="rb-log-ev">{{ row.event }}</span>
								<!-- a run's own line ("run started", then how it ended) names no block -->
								<span v-if="row.nodeId" class="rb-log-who"><Breakable :text="row.label" /></span>
							</span>
							<span v-if="row.visible" class="rb-log-txt">{{ row.visible }}</span>
						</span>
						<Icon
							v-if="row.canExpand"
							:name="expanded.has(row.key) ? 'carbon:chevron-down' : 'carbon:chevron-right'"
							:size="13"
							class="rb-log-caret"
						/>
					</div>
					<div v-if="row.canExpand && expanded.has(row.key)" :id="`${LOG_DETAIL_PREFIX}-${row.domKey}`" class="rb-log-detail">
						<!-- DE-7: a logic block's sentence, as its card reads it -->
						<div v-if="row.sentence" class="rb-log-sentence" data-test="log-sentence"><BlockSentence :sentence="row.sentence" size="row" /></div>
						<div v-if="row.inputs.length" class="rb-log-inputs">
							<div class="rb-log-inputs-h">Inputs received</div>
							<div v-for="inp in row.inputs" :key="inp.name" class="rb-log-inrow">
								<span class="rb-log-in-k">{{ inp.name }}</span>
								<span class="rb-log-in-kind">{{ inp.kind }}</span>
								<span class="rb-log-in-v">{{ visibleOf(inp.value) }}</span>
							</div>
						</div>
						<div v-if="row.hasOutput" class="rb-log-output">
							<div class="rb-log-inputs-h">Output</div>
							<JsonTree variant="summary" :data="row.output" :label="row.label" :truncation="row.truncation" />
						</div>
					</div>
				</div>
			</div>

			<!-- what a click does, and what Download gives -->
			<div v-if="variant !== 'logs'" class="rbc-pf rb-log-foot">
				<span class="rbc-x rbc-mu rbc-t12">An entry selects its block</span>
				<span class="rbc-mu3 rbc-t11">.log · run .json</span>
			</div>

			<div class="rb-sr" role="status" aria-live="polite">{{ liveMsg }}</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { BlockSentence as Sentence } from "./blockSentence"
import type { PlaybookNodeType } from "@/types/playbooks.d"
// The Debugger and per-block Logs (D17, SOAR's debugger): a timestamped, filterable log of every block's
// transition, each entry expanding to the resolved inputs it received and its output (JsonTree). The run row,
// a recent-runs picker, "Test against alert #" and a real gated Dry run / Run drive the debugger; the Logs
// tab reuses the same log forced to the selected block. Two-way sync: clicking an entry selects and centres
// its block, selecting a block filters the Logs tab. Every untrusted string is bound as a text node, never as
// raw markup; the log is mono, wraps and never clamps; the growing log is announced only through a throttled region.
import { NDropdown, NInputNumber, NSelect } from "naive-ui"
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { runSentences } from "./blockSentence"
import BlockSentence from "./BlockSentence.vue"
import { recentRunRow, RUN_STATUS_VIEW, runEndNotice, timelineLabel } from "./blockView"
import Breakable from "./Breakable.vue"
import { writeClipboard } from "./clipboard"
import JsonTree from "./JsonTree.vue"
import { downloadText, exportFileName } from "./resultExport"
import { truncationNote } from "./resultShape"
import RunHistoryMore from "./RunHistoryMore.vue"
import { entryInputs, entryTime, formatLog, logEntryKeys, viewedRunEntities } from "./runLog"
import { simulationState } from "./runState"
import RunTimeline from "./RunTimeline.vue"
import RunUnavailableNotice from "./RunUnavailableNotice.vue"
import { vSelectLabel } from "./selectLabel"
import { WIDE_SELECT } from "./selectMenu"
import { onlyWaitsForShuffleInput, WAITING_INPUT_VIEW } from "./shuffleWaiting"
import StatusChip from "./StatusChip.vue"
import { logRowLabel, outerBlockId } from "./subplaybookRuns"
import { stripHidden, visibleText } from "./untrustedText"

// The variants: `run` is the Run pane's controls and timeline (no log); `runlog` the whole run's log, with its
// filters (the right pane's Run log tab); `logs` the same log held to the selected block (a block's Log tab).
// `debugger` is both halves in one panel.
const props = withDefaults(
	defineProps<{
		variant?: "debugger" | "logs" | "run" | "runlog"
		/**
		 * The `run` variant: whether the Run pane's inputs editor ("Change") is open, which is where the alert number
		 * and Load belong. Unset (the panel on its own): the field is always shown.
		 */
		editInputs?: boolean
	}>(),
	{ variant: "debugger", editInputs: undefined }
)
const hasLog = computed(() => props.variant !== "run")

const {
	runId,
	nodeTypes,
	runStatus,
	runNodes,
	nodeLabels,
	typeLabels,
	selectedId,
	nodes,
	entities,
	customerCode,
	launchedAlertId,
	runLog,
	replayRunId,
	replayFrom,
	replayWiring,
	history,
	loadHistory,
	// RB-18D: older test contexts may lack these two, so they are read optionally
	historyState,
	loadOlderHistory,
	openRun,
	launch,
	// RB-13: Run goes through the top bar's launch gate; older test contexts may lack these two, so they are read optionally
	launchGuarded,
	running,
	testAgainstAlert,
	// RB-3: older test contexts may lack these three, so they are read optionally
	clearAlert,
	alertLoading,
	alertLoadingId,
	selectLogBlock,
	editAsNewPlaybook,
	innerFocusId,
	// D33
	canCancelRun,
	cancelRun,
	deciding
} = useBuilderContext()

const FILTER_TABS = [
	{ key: "all", label: "All" },
	{ key: "selected", label: "Selected" },
	{ key: "problems", label: "Problems" }
] as const
type FilterKey = (typeof FILTER_TABS)[number]["key"]
// The Run log leaves "Selected" out: the selected block's entries are its own Log tab, beside its result.
const filterTabs = computed(() => (props.variant === "runlog" ? FILTER_TABS.filter(f => f.key !== "selected") : FILTER_TABS))

const filter = ref<FilterKey>("all")
const search = ref("")
const wrap = ref(true)
const follow = ref(true)
// PB-10: the expanded log entries by their stable key (logEntryKeys), never their index, which shifts when an earlier
// entry is added; cleared when another run opens
const expanded = ref<Set<string>>(new Set())
const testAlert = ref<number | null>(null)
// RB-3: the typed id mirrors the loaded alert (?alert=, a successful Load, Clear alert); a different number typed but
// not loaded blocks Run and Dry run, which always launch against the loaded alert
const loadedAlert = computed(() => launchedAlertId?.value ?? null)
watch(
	loadedAlert,
	id => {
		testAlert.value = id
	},
	{ immediate: true }
)
const isAlertLoading = computed(() => !!alertLoading?.value)
// the alert being loaded (a Load from here or ?alert=), named by the loading note
const loadingAlert = computed(() => alertLoadingId?.value ?? null)
const typedDiffers = computed(() => testAlert.value != null && testAlert.value !== loadedAlert.value)
const launchBlocked = computed(() => typedDiffers.value || isAlertLoading.value)
// The Run pane shows the alert number with its inputs editor; a number typed but not loaded keeps it in view
const alertFieldShown = computed(() => props.editInputs !== false || typedDiffers.value)
// RB-13: a launch in flight disables both, as the top bar's loading Launch and disabled Dry run do
const isRunning = computed(() => !!running?.value)
const noteUid = useId()
// RB-40: an expandable log row names the detail block it opens (aria-controls), by this prefix and the row's stable key
// (PB-10), URI-encoded since an event holds spaces
const LOG_DETAIL_PREFIX = `rb-dbg-log-${noteUid}`
const HINT_ID = `rb-dbg-test-alert-hint-${noteUid}`
const LOADING_NOTE_ID = `rb-dbg-test-alert-loading-${noteUid}`
// RB-20: each label names its control for assistive tech, with ids unique per panel instance
const RECENT_LABEL_ID = `rb-dbg-recent-label-${noteUid}`
const TEST_ALERT_INPUT_ID = `rb-dbg-test-alert-input-${noteUid}`
// the note that says why Run and Dry run are off, for aria-describedby (none when they aren't blocked by the alert)
const launchNoteId = computed(() => (isAlertLoading.value ? LOADING_NOTE_ID : typedDiffers.value ? HINT_ID : undefined))
const liveMsg = ref("")
const recentLoading = ref(false)
// RB-20: the Recent runs menu open or closed (aria-expanded on the select's focusable element)
const recentOpen = ref(false)
const scrollEl = ref<HTMLElement | null>(null)

const isDryRun = computed(() => !!runStatus.value?.dry_run)
// RB-5 / RB-6: how the open run ended, when its status word can't say it (an internal error; a changed endpoint mode)
const endNotice = computed(() => runEndNotice(runStatus.value))
// D26: the open run was launched simulated (R11), and whether its change actions' own results bear that out: the
// "Simulated" tag only while every change that ran says it was faked, never on the launch flag alone.
const simulation = computed(() => simulationState(runStatus.value))
// SB-15: a run whose interrupted blocks only wait for a User Input answer in Shuffle needs that answer, not a resume
const interruptedTag = computed(() =>
	!isDryRun.value && onlyWaitsForShuffleInput(runStatus.value?.nodes) ? WAITING_INPUT_VIEW.word : "Interrupted · needs resume"
)
const isSimulated = computed(() => simulation.value === "simulated")
const isSimulatedLive = computed(() => simulation.value === "simulated-live")
const nodesCount = computed(() => nodes.value.length)

// The blocks by id, for resolving an entry's label, inputs and output.
const nodeById = computed(() => Object.fromEntries(nodes.value.map(n => [n.id, n])))
// PB-10: the entity values of the run on screen (its status's own), never the Run inputs edited since; the builder's
// only before the run's first status
const runEntities = computed(() => viewedRunEntities(runStatus?.value, entities))
// The run shape resolvedInputs reads: the run's entity values and each block's result data by id.
const resolveRun = computed(() => ({
	entities: runEntities.value,
	resultsById: Object.fromEntries(nodes.value.map(n => [n.id, n.data.result ?? null]))
}))

function resolveLabel(id: string | null): string {
	if (!id) return "run"
	const node = nodeById.value[id]
	if (node) return timelineLabel(id, node.data.def.type, nodeLabels.value, typeLabels.value)
	// D24: a sub-playbook's inner block is a run row, not a canvas block: named from that row (its own name, else its
	// type) behind its outer block, as the Run timeline names it, so two inner blocks of one type read apart.
	const run = runNodes.value.find(r => r.node_id === id)
	if (run) return logRowLabel(run, nodeLabels.value, typeLabels.value)
	return timelineLabel(id, "", nodeLabels.value, typeLabels.value)
}

// DE-7: each logic block's sentence by id, for the timeline rows and the expanded log entries: what the run evaluated
// (its recorded graph, else a Decision's own result), never a binding edited since; a sub-playbook's inner blocks too
const sentences = computed((): Map<string, Sentence> => {
	const defs: Record<string, PlaybookNodeType> = Object.fromEntries((nodeTypes?.value ?? []).map(t => [t.type, t]))
	return runSentences({
		canvas: nodes.value.map(n => ({ id: n.id, def: n.data.def, bindings: n.data.bindings ?? {}, result: n.data.result ?? null })),
		recorded: runStatus?.value?.graph ?? null,
		rows: runNodes?.value ?? [],
		defs,
		labels: nodeLabels?.value ?? {},
		entities: runEntities.value
	})
})

// The inner row a Debugger or timeline click focused (D24), marked on its own timeline row.
const innerFocus = computed(() => innerFocusId?.value ?? null)

// An entry belongs to the selected block when it is that block's own, or an inner block of the selected sub-playbook
// block (D24: a sub-playbook's log entries carry its inner ids, never its own).
function isSelectedEntry(nodeId: string | null): boolean {
	const sel = selectedId.value
	if (!nodeId || !sel) return false
	return nodeId === sel || outerBlockId(nodeId) === sel
}

// Each log entry as a render row: its time, level, resolved block name, event, visible text, and (when it can
// expand) the inputs it received and its output. Built off runLog, which reads each block's result, so an
// approval/prompt transition appears here with no extra wiring.
// PB-12: the run's own row of each block (the server's, carrying what it recorded the block received).
const runRowById = computed(() => new Map(runNodes.value.map(r => [r.node_id, r])))
const entries = computed(() => {
	const keys = logEntryKeys(runLog.value)
	// the day the log starts on: an entry of that day shows its time of day, a later one its date too
	const firstDay = runLog.value.length ? dayOf(entryTime(runLog.value[0].ts)) : ""
	return runLog.value.map((e, i) => {
		const node = e.nodeId ? nodeById.value[e.nodeId] : null
		// PB-12: what the run recorded the block received (its row, else the block's result), never the canvas's
		// bindings edited since; those are read only for an older run that recorded nothing.
		const runRow = e.nodeId ? runRowById.value.get(e.nodeId) : undefined
		const row = runRow ?? node?.data.result ?? null
		const inputs = e.nodeId ? entryInputs(row, node ? { bindings: node.data.bindings, result: node.data.result } : null, resolveRun.value) : []
		// PB-12: the output from the same row (an inner sub-playbook block has no canvas block to read it from)
		const output = runRow?.data ?? node?.data.result?.data
		const hasOutput = output !== undefined && output !== null
		// The block's own note that it cut a list (R46), shown on that list's row as under Block results.
		const truncation = hasOutput ? truncationNote(output) : null
		const sentence = e.nodeId ? (sentences.value.get(e.nodeId) ?? null) : null
		return {
			key: keys[i],
			domKey: encodeURIComponent(keys[i]),
			nodeId: e.nodeId,
			level: e.level,
			event: e.event,
			time: entryTime(e.ts),
			clock: clockOf(entryTime(e.ts), firstDay),
			visible: visibleText(e.text),
			label: resolveLabel(e.nodeId),
			inputs,
			output,
			hasOutput,
			truncation,
			sentence,
			canExpand: inputs.length > 0 || hasOutput || !!sentence,
			search: stripHidden(`${resolveLabel(e.nodeId)} ${e.event} ${e.text} ${sentence?.text ?? ""}`).toLowerCase()
		}
	})
})

/** An entry's dot by its level: filled for OK, a warning and an error; a ring for the rest (started, skipped, run lines). */
const DOT_CLASS: Record<string, string> = { ok: "rbc-dot--ok", warn: "rbc-dot--warn", error: "rbc-dot--err" }

/** The day of a "YYYY-MM-DD HH:MM:SS.mmm" stamp. */
function dayOf(stamp: string): string {
	return stamp.split(" ")[0] ?? ""
}
/** A stamp as the row shows it: the time of day while the entry is of the log's first day (the row's title holds the stamp whole). */
function clockOf(stamp: string, firstDay: string): string {
	const [day, time] = stamp.split(" ")
	return time && day === firstDay ? time : stamp
}

// The Logs tab forces the filter to the selected block; the Debugger honours the chosen filter.
const effectiveFilter = computed<FilterKey>(() => (props.variant === "logs" ? "selected" : filter.value))

const filteredEntries = computed(() => {
	const q = stripHidden(search.value).trim().toLowerCase()
	return entries.value.filter(row => {
		if (effectiveFilter.value === "selected" && !isSelectedEntry(row.nodeId)) return false
		if (effectiveFilter.value === "problems" && row.level !== "error" && row.level !== "warn") return false
		if (q && !row.search.includes(q)) return false
		return true
	})
})

// How many entries the Problems filter holds, said on its button
const problemCount = computed(() => entries.value.filter(row => row.level === "error" || row.level === "warn").length)

// A run that has settled (completed, failed, cancelled) gets no more entries, so its empty lines never say "yet".
const RUN_SETTLED = new Set(["completed", "failed", "cancelled"])
const runSettled = computed(() => RUN_SETTLED.has(runStatus.value?.status ?? ""))

// what an empty list means: no block selected (checked first: the selection, not the search, empties the list then),
// a search that found nothing, a block with no entries, a clean run, or just nothing yet
const noneText = computed(() => {
	if (effectiveFilter.value === "selected" && !selectedId.value) return "Select a block to see its log entries."
	if (stripHidden(search.value).trim()) return "No log entries match the search."
	if (effectiveFilter.value === "selected")
		return runSettled.value ? "This block has no log entries in this run." : "No log entries for this block yet."
	if (effectiveFilter.value === "problems") return "No problems in this run."
	return runSettled.value ? "No log entries in this run." : "No log entries yet."
})

function visibleOf(v: string): string {
	return visibleText(v)
}

function onEntryClick(row: { key: string; nodeId: string | null; canExpand: boolean }) {
	if (row.nodeId) selectLogBlock(row.nodeId)
	if (!row.canExpand) return
	const next = new Set(expanded.value)
	if (next.has(row.key)) next.delete(row.key)
	else next.add(row.key)
	expanded.value = next
}

// PB-10: another run's entries never open expanded
watch(runId, () => {
	expanded.value = new Set()
})

const replayFromLabel = computed(() => (replayFrom.value ? entryTime(Date.parse(withZ(replayFrom.value))) || replayFrom.value : ""))
// A naive-UTC timestamp needs a Z so it reads as UTC; an already-zoned one is left alone.
function withZ(iso: string): string {
	const s = iso.trim()
	return /(?:Z|[+-]\d{2}:?\d{2})$/i.test(s) || !s.includes("T") ? s : `${s}Z`
}

// "alert #N · customer C" (either part alone when the other is unset); null when neither is set. Nothing cut.
function targetText(aid: number | null | undefined, cc: string | null | undefined): string | null {
	const parts: string[] = []
	if (aid) parts.push(`alert #${aid}`)
	if (cc) parts.push(`customer ${visibleText(cc)}`)
	return parts.length ? parts.join(" · ") : null
}
// RB-30: what the viewed run acts on: its own alert and customer once its status is held (a run of no alert never takes
// the builder's), else (a launch not answered yet) the ones it was launched with.
const runTargetLine = computed(() => {
	const st = runStatus.value
	if (st) return targetText(st.alert_id, st.customer_code) ?? "no alert"
	return targetText(launchedAlertId.value, customerCode.value) ?? "no alert"
})
// RB-30: the NEXT Run's target, not the viewed run's: exactly the alert and customer runContext() sends (a reopened run's
// were adopted by the builder); an alert still loading is named as such (Run waits for it).
const launchTargetLine = computed(() => {
	const loading = alertLoadingId?.value
	if (loading) return `alert #${loading} once it loads`
	return targetText(launchedAlertId.value, customerCode.value) ?? "no alert (the next run names none)"
})

// The Run pane's help under (or, while a run is open, on) Dry run and Launch
const launchHelp = computed(
	() => `Dry run executes nothing. Launch keeps every gate (approval, scope, customer, host). Write-backs land on ${launchTargetLine.value}.`
)

// DE-9: a past run as every list of runs says it: the playbook's name first, then its status word (RUN_STATUS_VIEW), its
// facts, when (no milliseconds) and the run id; untrusted names through visibleText, nothing cut
const recentOptions = computed(() =>
	history.value.map(r => {
		const row = recentRunRow(r)
		const parts = [visibleText(row.name), row.view.word, ...row.meta.map(m => visibleText(m)), row.time?.local ?? "", r.run_id]
		const label = parts.filter(Boolean).join(" · ")
		return {
			label: `${label}${r.simulated ? " (launched simulated)" : ""}${r.needs_resume ? " · needs resume" : ""}`,
			value: r.run_id
		}
	})
)
function onPickRecent(id: string | null) {
	if (id) openRun(id)
}
function onLoadTest() {
	if (testAlert.value && !isAlertLoading.value) testAgainstAlert(testAlert.value)
}
function onClearAlert() {
	clearAlert?.()
}
// RB-13: the dry run keeps no issue gate (it executes nothing), only the in-flight one the top bar has
function onDryRun() {
	if (launchBlocked.value || isRunning.value) return
	launch(true)
}
// RB-13: Run asks exactly as the top bar's Launch does (a server error the launch gate refuses, or unresolved issues)
function onRun() {
	if (launchBlocked.value || isRunning.value) return
	launchGuarded?.()
}

async function copyRunId() {
	if (runId.value) {
		const ok = await writeClipboard(runId.value)
		liveMsg.value = ok ? "Run id copied" : "Couldn't copy the run id"
	}
}
async function copyLog() {
	const ok = await writeClipboard(formatLog(runLog.value, resolveLabel))
	liveMsg.value = ok ? "Log copied" : "Couldn't copy the log"
}
function downloadLog() {
	downloadText(formatLog(runLog.value, resolveLabel), exportFileName(runId.value || "run", "log", "log"), "text/plain")
}
// Download's two files: the log as text, and the run (its status, inputs and every block's row) as JSON
const downloadOptions = computed(() => [
	{ key: "log", label: "Log as text (.log)", disabled: !entries.value.length },
	{ key: "json", label: "Run as JSON (run .json)", disabled: !runId.value }
])
function onDownload(key: string | number) {
	if (key === "log") downloadLog()
	else if (key === "json") downloadJson()
}
function downloadJson() {
	const run = {
		run_id: runId.value,
		status: runStatus.value?.status ?? null,
		dry_run: isDryRun.value,
		created_at: runStatus.value?.created_at ?? null,
		completed_at: runStatus.value?.completed_at ?? null,
		entities: runEntities.value,
		nodes: runNodes.value
	}
	downloadText(JSON.stringify(run, null, 2), exportFileName(runId.value || "run", "run", "json"), "application/json")
}

// --- follow / scroll ----------------------------------------------------------------------------
function scrollToBottom() {
	nextTick(() => {
		const el = scrollEl.value
		if (el) el.scrollTop = el.scrollHeight
	})
}
function onScroll() {
	const el = scrollEl.value
	if (!el) return
	// The user scrolling up turns Follow off, so auto-scroll never fights them.
	const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 24
	if (!atBottom && follow.value) follow.value = false
}
watch(
	() => filteredEntries.value.length,
	() => {
		if (follow.value) scrollToBottom()
	}
)
watch(follow, v => {
	if (v) scrollToBottom()
})

// --- throttled aria-live (one announcement per ~1.5s, never on every poll) -----------------------
let liveTimer: ReturnType<typeof setTimeout> | null = null
let livePending = false
function announce() {
	const n = filteredEntries.value.length
	const last = filteredEntries.value[n - 1]
	liveMsg.value = n ? `${n} entries · last ${last.event}` : "No log entries"
}
watch(
	() => filteredEntries.value.length,
	() => {
		if (liveTimer) {
			livePending = true
			return
		}
		announce()
		liveTimer = setTimeout(() => {
			liveTimer = null
			if (livePending) {
				livePending = false
				announce()
			}
		}, 1500)
	}
)

onMounted(() => {
	recentLoading.value = true
	Promise.resolve(loadHistory()).finally(() => {
		recentLoading.value = false
	})
})
onBeforeUnmount(() => {
	if (liveTimer) clearTimeout(liveTimer)
})
</script>

<style scoped lang="scss">
.rb-dbg { display: flex; flex-direction: column; min-width: 0; font-size: 13px; color: var(--rb-fg); }
/* the all-in-one panel keeps its own rhythm */
.rb-dbg--debugger { gap: 10px; font-size: 12px; }
/* a log in the right pane fills it: the bar on top, the entries scrolling, the footer at the bottom */
.rb-dbg--logs, .rb-dbg--runlog { height: 100%; min-height: 0; }
/* DataPanel wraps a log in its padded, scrolling body: the log draws edge to edge and scrolls on its own */
:global(.rb-scope .rb-data-body:has(> .rb-dbg--runlog)),
:global(.rb-scope .rb-data-body:has(> .rb-dbg--logs)) { padding: 0; overflow: hidden; /* rb-clip: the log's own list scrolls inside; no text is cut */ }

// --- the Run pane's half -------------------------------------------------------------------------
.rb-dbg--run .rb-dbg-top { gap: 12px; border-bottom: 1px solid var(--rb-hair); }
.rb-dbg-cmds {
	display: flex; flex-wrap: wrap; gap: 8px; min-width: 0;
	.rbc-btn { white-space: nowrap; /* rb-nowrap: a command's two words stay together; in a narrow pane the row wraps instead */ }
}
.rb-dbg--run .rb-dbg-help { color: var(--rb-fg-3); line-height: 1.4; }
.rb-dbg-tl-empty {
	display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 22px 20px; text-align: center; color: var(--rb-fg-3);
	p { margin: 0; font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); }
}
.rb-dbg--run {
	.rb-dbg-test-row { gap: 8px; }
	.rb-dbg-test-id { flex: 1 1 96px; width: auto; min-width: 0; --n-font-size: 13px !important; :deep(.n-input) { --n-font-size: 13px !important; } }
	.rb-dbg-dest { font-size: 11px; line-height: 1.4; }
	.rb-dbg-replay { padding: 8px 10px; border-color: var(--rb-hair); border-radius: var(--rb-r); background: var(--rb-raise); font-size: 12px; }
	/* the status region holds no height while it says nothing */
	.rb-dbg-test-status:empty { display: none; }
}

// --- the all-in-one debugger's controls ----------------------------------------------------------
.rb-dbg-run { display: flex; align-items: center; gap: 8px; min-width: 0; }
.rb-dbg-run-k { flex-shrink: 0; font-weight: 600; color: var(--rb-fg-2); }
.rb-dbg-run-v { min-width: 0; overflow-wrap: anywhere; font-family: var(--rb-mono); font-size: 12px; color: var(--rb-fg); }
.rb-dbg-text {
	flex-shrink: 0; border: 1px solid var(--rb-line); border-radius: var(--rb-rs); padding: 2px 8px; background: var(--rb-raise);
	color: var(--rb-fg-2); font-size: 12px; cursor: pointer;
	&:hover:not(:disabled) { border-color: var(--primary-color); color: var(--rb-ink-primary); }
	&.on { border-color: var(--primary-color); color: var(--rb-ink-primary); }
	&:disabled { opacity: 0.45; cursor: default; }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
	&.rb-dbg-run-btn { color: var(--rb-ink-info); font-weight: 600; }
	&.rb-dbg-cancel { color: var(--rb-ink-error); font-weight: 600; }
}
.rb-dbg-dest { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0; color: var(--rb-fg-2); }
.rb-dbg-dest-t { min-width: 0; overflow-wrap: anywhere; }
.rb-dbg--debugger .rb-dbg-tag {
	flex-shrink: 0; padding: 1px 7px; border-radius: var(--rb-rs); background: color-mix(in srgb, var(--info-color) 16%, transparent);
	color: var(--rb-ink-info); font-size: 11px; font-weight: 600;
	&.rb-dbg-tag--sim { background: color-mix(in srgb, var(--warning-color) 14%, transparent); color: var(--rb-ink-warning); }
	&.rb-dbg-tag--sim-live { background: color-mix(in srgb, var(--error-color) 12%, transparent); color: var(--rb-ink-error); }
	&.rb-dbg-tag--muted { background: var(--rb-fill); color: var(--rb-fg-2); }
}
.rb-dbg-replay {
	display: flex; align-items: center; flex-wrap: wrap; gap: 7px; padding: 7px 10px; border: 1px solid var(--rb-line);
	border-radius: var(--rb-r); background: var(--rb-sunken); min-width: 0;
}
.rb-dbg-replay-i { flex-shrink: 0; color: var(--rb-fg-2); }
.rb-dbg-replay-t { flex: 1 1 140px; min-width: 0; overflow-wrap: anywhere; color: var(--rb-fg); }
.rb-dbg-replay-id { font-family: var(--rb-mono); overflow-wrap: anywhere; }
.rb-dbg-note { margin: 0; font-size: 11px; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-dbg-warn { color: var(--rb-ink-warning); }
.rb-dbg-field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.rb-dbg-lbl { font-size: 11px; font-weight: 600; color: var(--rb-fg-2); }
.rb-dbg-select { min-width: 0; }
.rb-dbg-test-row { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0; }
.rb-dbg-test-id { width: 110px; }

// --- the log -------------------------------------------------------------------------------------
.rb-log-wrap { display: flex; flex-direction: column; min-width: 0; min-height: 0; flex: 1; }
.rb-dbg--debugger .rb-log-wrap { border: 1px solid var(--rb-hair); border-radius: var(--rb-r); background: var(--rb-raise); }
.rb-dbg .rb-log-bar { flex: none; gap: 8px; border-bottom: 1px solid var(--rb-hair); }
.rb-log-run { display: flex; align-items: center; gap: 8px; min-width: 0; }
.rb-log-run-id { flex: 1 1 0; min-width: 0; padding: 0; background: none; overflow-wrap: anywhere; font: 400 11px/1.35 var(--rb-mono); color: var(--rb-fg-2); }
.rb-log-mode { display: flex; flex-wrap: wrap; gap: 6px; min-width: 0; }
.rb-log-find { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; }
.rb-log-search { flex: 1 1 120px; min-width: 0; cursor: text; }
.rb-log-search-i { flex-shrink: 0; }
.rb-log-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0; }
.rb-log-empty {
	display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 22px 20px; text-align: center; color: var(--rb-fg-3);
	p { margin: 0; font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); }
}
.rb-log { flex: 1; min-height: 0; overflow-y: auto; font-size: 13px; line-height: 1.35; scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent; }
.rb-dbg--debugger .rb-log { max-height: 60vh; /* rb-cap: scrolls inside */ }
.rb-log-none { margin: 0; padding: 16px 12px; text-align: center; color: var(--rb-fg-2); font-size: 12px; }
.rb-log-row {
	border-bottom: 1px solid var(--rb-hair);
	&.sel { background: color-mix(in srgb, var(--primary-color) 9%, transparent); }
}
.rb-log-line {
	min-height: 34px; padding: 6px 12px; display: flex; align-items: flex-start; gap: 8px; cursor: default;
	&.selectable { cursor: pointer; }
	&.selectable:hover { background: var(--rb-fill); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
}
.rb-log-dot { margin-top: 5px; }
.rb-log-main { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.rb-log-head { display: flex; align-items: baseline; flex-wrap: wrap; column-gap: 8px; min-width: 0; }
.rb-log-time { flex: none; font: 400 11px/1.3 var(--rb-mono); color: var(--rb-fg-3); white-space: pre-wrap; }
.rb-log-ev { font-weight: 600; overflow-wrap: anywhere; }
.rb-log-who { flex: 1 1 60px; min-width: 0; overflow-wrap: anywhere; color: var(--rb-fg); }
.rb-log-txt {
	min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; font-size: 11px; line-height: 1.4; color: var(--rb-fg-2);
	.lv-error > .rb-log-main > & { color: var(--rb-ink-error); }
	.lv-warn > .rb-log-main > & { color: var(--rb-ink-warning); }
}
.rb-log-caret { flex-shrink: 0; margin-top: 3px; color: var(--rb-fg-3); }
// Wrap turned off: each line keeps its length and the log scrolls sideways instead of hiding anything.
.rb-log--nowrap {
	overflow-x: auto;
	.rb-log-row { width: max-content; min-width: 100%; }
	.rb-log-main { flex: none; }
	.rb-log-head { flex-wrap: nowrap; }
	.rb-log-who { flex: none; }
	.rb-log-txt { white-space: pre; }
}
.rb-log-detail { padding: 2px 12px 10px 28px; font-size: 12px; }
/* DE-7: a logic block's sentence, above what it received */
.rb-log-sentence { min-width: 0; margin: 4px 0 2px; overflow-wrap: anywhere; }
.rb-log-inputs-h { margin: 4px 0 2px; font-size: 11px; font-weight: 600; color: var(--rb-fg-2); }
.rb-log-inrow { display: grid; grid-template-columns: minmax(70px, 24%) auto 1fr; column-gap: 8px; padding: 1px 0; font-family: var(--rb-mono); }
.rb-log-in-k { min-width: 0; overflow-wrap: anywhere; color: var(--rb-fg-2); }
.rb-log-in-kind { flex-shrink: 0; font-size: 11px; color: var(--rb-fg-3); }
.rb-log-in-v { min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--rb-fg); }
.rb-log-output { margin-top: 4px; }
.rb-dbg .rb-log-foot { flex: none; }

.rb-sr {
	position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; border: 0;
	overflow: hidden; /* rb-clip: sr-only, hides no readable text */
	clip: rect(0, 0, 0, 0);
	white-space: nowrap; /* rb-nowrap: sr-only */
}
</style>
