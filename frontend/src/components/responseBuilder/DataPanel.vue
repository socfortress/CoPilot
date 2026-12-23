<template>
	<div class="rb-data rbc-pane" :class="`rb-data--${mode}`">
		<!-- Build: the selected block's settings, or the playbook's own -->
		<template v-if="mode === 'build'">
			<div class="rbc-tabs rb-data-modehead" role="tablist" aria-label="Inspector">
				<button
					v-for="t in BUILD_TABS"
					:key="t.key"
					type="button"
					role="tab"
					class="rbc-tab rb-data-modetab"
					:class="{ on: buildTab === t.key, 'rb-data-modetab--off': t.key === 'block' && !selectedId }"
					:aria-selected="buildTab === t.key ? 'true' : 'false'"
					:data-test="`inspector-tab-${t.key}`"
					@click="inspectorTab = t.key"
				>
					{{ t.label }}
				</button>
				<span class="rbc-x rbc-mu3 rbc-t11 rb-data-modenote">{{ selectedId ? "" : "no block selected" }}</span>
				<!-- over the canvas, with no block header to carry it: the pane's Close ends its tab row, where Hide sits when docked -->
				<button
					v-if="rowClose"
					type="button"
					class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-float-close"
					:title="closeLabel"
					:aria-label="closeLabel"
					data-test="data-row-close"
					@click="ws.collapse('right')"
				>
					<Icon name="carbon:close" :size="16" />
				</button>
				<PaneFoldButton />
			</div>
			<div v-show="buildTab === 'block'" class="rb-data-pane rb-build-config" role="tabpanel" aria-label="Block">
				<BlockConfig v-if="selectedNode" />
				<!-- Start and End hold no settings: their inputs and outcome belong to a run -->
				<div v-else-if="terminalSelected" class="rb-data-empty" data-test="inspector-terminal">
					<Icon :name="terminalSelected === 'start' ? 'carbon:play-filled-alt' : 'carbon:flag'" :size="26" class="rb-data-empty-i" />
					<p>{{ terminalSelected === "start" ? START_HINT : END_HINT }}</p>
					<button type="button" class="rbc-btn rbc-btn--ter" @click="setMode('run')">
						<Icon :name="rbIcon('carbon:play-filled-alt')" :size="14" />
						Open Run
					</button>
				</div>
				<div v-else class="rb-data-empty">
					<Icon name="carbon:settings-adjust" :size="26" class="rb-data-empty-i" />
					<p>Select a block to configure it.</p>
				</div>
			</div>
			<div v-show="buildTab === 'playbook'" class="rb-data-pane" role="tabpanel" aria-label="Playbook">
				<PlaybookTab />
			</div>
		</template>

		<!-- Run: the selected block (what it will receive, then its result and log), or the whole run's log -->
		<template v-else>
			<div class="rbc-tabs rb-data-modehead" role="tablist" aria-label="Run data">
				<button
					v-for="t in RUN_TABS"
					:key="t.key"
					type="button"
					role="tab"
					class="rbc-tab rb-data-modetab"
					:class="{ on: runTab === t.key }"
					:aria-selected="runTab === t.key ? 'true' : 'false'"
					:data-test="`data-tab-${t.key}`"
					@click="dataTab = t.key"
				>
					{{ t.label }}
				</button>
				<span class="rbc-x rb-data-modenote" />
				<!-- the pane's own commands end its row: maximize, then fold or close; the block's sit in the block's header -->
				<span class="rb-data-tools">
					<!-- RB-41: where focus goes as the pane is maximized or restored with focus stranded (ResizablePane) -->
					<button
						type="button"
						class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-data-btn"
						data-rb-cover-focus
						:class="{ on: ws.maximized.value, 'rbc-btn--on': ws.maximized.value }"
						:disabled="!ws.canMaximize.value"
						:title="ws.maximized.value ? 'Restore the Data pane (Esc)' : 'Maximize over the canvas'"
						:aria-label="ws.maximized.value ? 'Restore the Data pane (Esc)' : 'Maximize over the canvas'"
						@click="ws.toggleMaximize()"
					>
						<Icon :name="ws.maximized.value ? 'carbon:minimize' : 'carbon:maximize'" :size="14" />
					</button>
				</span>
				<!-- over the canvas, with no block header to carry it: the pane's Close ends its tab row, where Hide sits when docked -->
				<button
					v-if="rowClose"
					type="button"
					class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-float-close"
					:title="closeLabel"
					:aria-label="closeLabel"
					data-test="data-row-close"
					@click="ws.collapse('right')"
				>
					<Icon name="carbon:close" :size="16" />
				</button>
				<PaneFoldButton />
			</div>
			<div v-show="runTab === 'results'" class="rb-data-pane rb-data-block" role="tabpanel" aria-label="Block">
				<!-- the block: its category tile, its name over "App · what it runs", and its status as a tag. The header stays with
				     no block selected, so ◀ ▶ (and the focus on them) never leave as stepping runs past the last block -->
				<div class="rbc-ph rb-data-head">
					<span v-if="shownNode" class="rbc-tile rbc-tile--lg" :class="`rbc-cat-${shownCategory}`">
						<Icon :name="rbIcon(shownNode.data.def.icon)" :size="18" />
					</span>
					<div class="rbc-x rb-data-which">
						<div v-if="shownNode" class="rbc-ph-name rb-data-name">{{ shownName }}</div>
						<div v-else class="rbc-mu" data-test="data-none">No block selected</div>
						<div v-if="shownSub" class="rbc-ph-sub" data-test="data-sub">{{ visibleText(shownSub) }}</div>
					</div>
					<!-- the block's status (and Close, over the canvas) above its own commands: ◀ ▶ in run order, and pin -->
					<div class="rb-data-side">
						<div v-if="shownNode" class="rb-data-side-top">
							<!-- DE-9: the block's status in the shared vocabulary (resultStatusView: icon + word + tone). DE-3: a dry run's
							     executed block reads "Would run" (info), never a green "OK"; SB-15: a Shuffle block waiting for a User Input
							     answer, or a read stopped at one, reads its own word with its icon, in the warning tone -->
							<StatusChip v-if="headStatus" class="rb-data-status" :view="headStatus" data-testid="rb-data-status" />
							<span v-else class="rbc-tag rb-data-notrun" data-test="data-not-run">Not run yet</span>
							<!-- over the canvas (a narrow window's overlay or sheet) the panel closes from its own header -->
							<button
								v-if="headClose"
								type="button"
								class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-float-close"
								title="Close the result"
								aria-label="Close the result"
								data-test="data-close"
								@click="ws.collapse('right')"
							>
								<Icon name="carbon:close" :size="16" />
							</button>
						</div>
						<span class="rb-data-tools">
							<button
								type="button"
								class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-data-btn"
								title="Previous block (run order)"
								aria-label="Previous block (run order)"
								:disabled="!runOrderIds.length"
								@click="step(-1)"
							>
								<Icon name="carbon:chevron-left" :size="15" />
							</button>
							<button
								type="button"
								class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-data-btn"
								title="Next block (run order)"
								aria-label="Next block (run order)"
								:disabled="!runOrderIds.length"
								@click="step(1)"
							>
								<Icon name="carbon:chevron-right" :size="15" />
							</button>
							<button
								type="button"
								class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-data-btn"
								:class="{ on: pinned, 'rbc-btn--on': pinned }"
								:title="pinned ? 'Unpin this block' : 'Pin this block'"
								:aria-label="pinned ? 'Unpin this block' : 'Pin this block'"
								:aria-pressed="pinned ? 'true' : 'false'"
								:disabled="!shownNode"
								@click="togglePin"
							>
								<Icon :name="pinned ? 'carbon:pin-filled' : 'carbon:pin'" :size="14" />
							</button>
						</span>
					</div>
				</div>

				<template v-if="shownNode">
					<!-- once it has a result: Summary | Table | JSON | Inputs | Log, with the footer saying who it ran as -->
					<ResultViewer
						v-if="shownNode.data.result"
						:key="shownNode.id"
						v-model:tab="viewTab"
						pane
						:extra-tabs="LOG_TABS"
						:result="shownNode.data.result"
						:node-id="shownNode.id"
						:label="shownName || shownNode.id"
						:block-labels="nodeLabels"
						:node-type="shownNode.data.def.type"
						:shuffle-summary-shown="isShuffleType(shownNode.data.def.type)"
						:ran-as
						:untrusted="outputUntrusted"
					>
						<template #summary-top>
							<!-- SH2: a Shuffle block's run (status, execution, steps) above its full result -->
							<!-- SB-15: its status and whether Check in Shuffle is offered, for a run waiting at a User Input step -->
							<ShuffleRunSummary
								v-if="isShuffleType(shownNode.data.def.type)"
								:data="shownNode.data.result.data"
								:status="shownNode.data.result.status"
								:can-check="shownNode.data.result.can_check_shuffle === true && !runGone"
								:step-results="hasStepResults"
								:recoverable="!runGone"
								@recover="openRecoveryCard(shownNode.id)"
							/>
							<!-- SB-16: a workflow block's own result of each step, in the run's order (a for-each wrapper has none at its
							     top level: its rows show theirs) -->
							<ShuffleStepResults
								v-if="isShuffleWorkflow(shownNode.data.def.type)"
								:key="`steps-${shownNode.id}`"
								:data="shownNode.data.result.data"
								:label="shownName || shownNode.id"
							/>
							<!-- SB-7: a for-each Shuffle read block's runs, one row per item; SB-9: a for-each datastore read's or write's
							     (renders nothing for any other result) -->
							<ShuffleForeachRuns
								v-if="isShuffleType(shownNode.data.def.type) || isShuffleDatastoreType(shownNode.data.def.type)"
								:key="shownNode.id"
								:data="shownNode.data.result.data"
								:label="shownName || shownNode.id"
								:node-type="shownNode.data.def.type"
							/>
							<!-- SB-6: "Recent runs of a Shuffle workflow": the runs Shuffle recorded, above the full result (a failed
							     block's error is ResultViewer's, said once) -->
							<ShuffleRecentRuns
								v-if="isShuffleRunsType(shownNode.data.def.type)"
								:key="shownNode.id"
								:data="shownNode.data.result.data"
								:label="shownName || shownNode.id"
							/>
							<!-- SB-26: "Read a Shuffle file": its details and its text content (as text only), above the full result (a
							     failed block's error is ResultViewer's, said once) -->
							<ShuffleFileResult
								v-if="isShuffleFileType(shownNode.data.def.type)"
								:key="`file-${shownNode.id}`"
								:data="shownNode.data.result.data"
								:status="shownNode.data.result.status"
								:label="shownName || shownNode.id"
								:block-labels="nodeLabels"
							/>
						</template>
						<template #log>
							<div class="rb-data-body"><DebuggerPanel variant="logs" /></div>
						</template>
					</ResultViewer>

					<!-- before it has one: what the block will receive, the approval it needs, the branch it hangs on -->
					<BlockPreRun v-else :key="`pre-${shownNode.id}`" :node="shownNode" :tab="preTab" :log-tab="hasRun || dataTab === 'logs'" @update:tab="setPreTab">
						<template #log>
							<div class="rb-data-body"><DebuggerPanel variant="logs" /></div>
						</template>
					</BlockPreRun>
				</template>
				<div v-else class="rb-data-empty" data-test="data-empty">
					<Icon name="carbon:data-view-alt" :size="26" class="rb-data-empty-i" />
					<p>Select a block to see its results.</p>
				</div>
			</div>
			<div v-show="runTab === 'debugger'" class="rb-data-pane" role="tabpanel" aria-label="Run log">
				<div class="rb-data-body">
					<DebuggerPanel variant="runlog" />
				</div>
			</div>
		</template>
	</div>
</template>

<script setup lang="ts">
// The right pane of the editor. In Build it is the inspector: the selected block's settings (BlockConfig) or the
// playbook's own (PlaybookTab: settings, issues, save as copy). In Run it is the selected (or pinned) block: before
// it has run, what it will receive (BlockPreRun); once it has a result, that result in one row of views (ResultViewer:
// Summary | Table | JSON | Inputs, and the block's own Log); or, on the pane's other tab, the whole run's log. The
// block's header carries its ◀ ▶ (run order) and pin; the pane's tab row ends with Maximize and the fold control.
import { computed, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "./BlockConfig.vue"
import { blockSubtitle } from "./blockNames"
import BlockPreRun from "./BlockPreRun.vue"
import { categoryOf, launchedInputs, resultStatusView, taintOf } from "./blockView"
import DebuggerPanel from "./DebuggerPanel.vue"
import { END_ID, START_ID } from "./graphView"
import { rbIcon } from "./icons"
import PaneFoldButton from "./PaneFoldButton.vue"
import PlaybookTab from "./PlaybookTab.vue"
import ResultViewer from "./ResultViewer.vue"
import { isShuffleDatastoreType, isShuffleType, isShuffleWorkflow } from "./shuffle"
import ShuffleFileResult from "./ShuffleFileResult.vue"
import { isShuffleFileType } from "./shuffleFiles"
import ShuffleForeachRuns from "./ShuffleForeachRuns.vue"
import ShuffleRecentRuns from "./ShuffleRecentRuns.vue"
import { isShuffleRunsType } from "./shuffleRuns"
import ShuffleRunSummary from "./ShuffleRunSummary.vue"
import { stepResultsView } from "./shuffleStepResults"
import ShuffleStepResults from "./ShuffleStepResults.vue"
import StatusChip from "./StatusChip.vue"
import { visibleText } from "./untrustedText"
import { stepFrom } from "./workspace"

// dataTab and dataPinnedId live in the builder context, not here, so folding the pane to its rail (which
// unmounts this component) keeps the analyst's tab and pinned block. The Logs and Debugger tab bodies live in
// DebuggerPanel (D17), so this pane no longer reads the run nodes/progress directly.

const ctx = useBuilderContext()
const { nodes, selectedId, selectedNode, runOrderIds, nodeLabels, ws, dataTab, dataPinnedId, mode, setMode, inspectorTab } = ctx

// Build: Block | Playbook. With nothing selected the playbook's own tab shows (there is no block to configure);
// selecting a block brings its settings forward.
const BUILD_TABS = [
	{ key: "block", label: "Block" },
	{ key: "playbook", label: "Playbook" }
] as const
const START_HINT = "Start has no settings: the alert and the run inputs are set in Run."
const END_HINT = "End has no settings: a run's outcome is shown in Run."
const buildTab = computed(() => (selectedId.value ? inspectorTab.value : "playbook"))
const terminalSelected = computed(() => (selectedId.value === START_ID ? "start" : selectedId.value === END_ID ? "end" : null))
watch(selectedId, id => {
	if (id) inspectorTab.value = "block"
})

// Run: Block (what it will receive, its result, its own log) | Run log. `dataTab` keeps its three values, so every
// caller that opens a block's results ("results"), its log ("logs") or the run's log ("debugger") still lands there.
const RUN_TABS = [
	{ key: "results", label: "Block" },
	{ key: "debugger", label: "Run log" }
] as const
const runTab = computed(() => (dataTab.value === "debugger" ? "debugger" : "results"))
/** The block's own log, a view the pane adds after the result's (ResultViewer `extraTabs`, drawn in its `log` slot). */
const LOG_TABS = [{ key: "log", label: "Log" }]

// A pinned block is held while the canvas selection moves; otherwise the pane follows the selection.
const pinned = computed(() => dataPinnedId.value !== null)
const shownId = computed(() => dataPinnedId.value ?? selectedId.value)
const shownNode = computed(() => nodes.value.find(n => n.id === shownId.value) ?? null)

// The result's view on screen (Summary, Table, JSON, Inputs), kept here per block; the block's Log is `dataTab`
// "logs", so "View logs" from anywhere opens it and "View results" leaves it.
const resultTab = ref("summary")
watch(shownId, () => {
	resultTab.value = "summary"
})
const viewTab = computed<string>({
	get: () => (dataTab.value === "logs" ? "log" : resultTab.value),
	set: v => {
		if (v === "log") {
			dataTab.value = "logs"
			return
		}
		resultTab.value = v
		if (dataTab.value === "logs") dataTab.value = "results"
	}
})
// before the block has a result: its inputs, or its log once a run is open
const preTab = computed<"inputs" | "log">(() => (dataTab.value === "logs" ? "log" : "inputs"))
function setPreTab(v: "inputs" | "log") {
	dataTab.value = v === "log" ? "logs" : "results"
}
const hasRun = computed(() => !!ctx.runId?.value)

// RB-28D: the open run can no longer be read by this analyst: no Check in Shuffle hint, no link to a recovery card
const runGone = computed(() => !!ctx.runUnavailableNotice?.value)
// DE-9: every status through the one shared view (blockView resultStatusView), as the card and the timeline show it.
// DE-3: a dry run's executed block (a dry run's sub-playbook rollup included, which carries no data of its own) reads
// "Would run"; SB-15: a Shuffle block waiting for a User Input answer or a read stopped at one reads its own word, so
// the header agrees with the run summary below it (never a grey "interrupted" or a red "Error")
const headStatus = computed(() => {
	const r = shownNode.value?.data.result
	return r ? resultStatusView(r) : null
})
// SB-16: a workflow block's ok data carries its Step results (shown below the run summary, whose step list then isn't
// repeated); a for-each wrapper has none at its top level
const hasStepResults = computed(() => {
	const n = shownNode.value
	return !!n && isShuffleWorkflow(n.data.def.type) && (stepResultsView(n.data.result?.data)?.steps.length ?? 0) > 0
})
// The block's name (D09) for the header and the result viewer, falling back to its type label then id.
const shownName = computed(() => (shownNode.value ? nodeLabels.value[shownNode.value.id] || shownNode.value.data.def.label : ""))
const shownCategory = computed(() => (shownNode.value ? categoryOf(shownNode.value.data.def) : "investigate"))
// "App · what it runs" (the card's subtitle): from the inputs the run recorded for a change awaiting approval, else the
// block's own bindings
const shownSub = computed(() => {
	const n = shownNode.value
	if (!n) return ""
	const { app, action } = blockSubtitle(n.data.def, launchedInputs(n.data.result) ?? n.data.bindings ?? {}, {
		playbookNames: ctx.playbookNames?.value
	})
	return [app, action].filter(Boolean).join(" · ")
})
// Who the block ran as, for the result's footer: an approved change runs as its approver (CLAUDE.md "Playbooks"),
// anything else as the run's launcher (the run's own record; absent on a context that has none)
const RAN_STATUSES = new Set(["ok", "empty", "error"])
const ranAs = computed(() => {
	const n = shownNode.value
	const r = n?.data.result
	if (!n || !r) return ""
	if (categoryOf(n.data.def) === "change" && r.decided_by && RAN_STATUSES.has(r.status)) return r.decided_by
	return ctx.runStatus?.value?.created_by ?? ""
})
// D03: a block whose output is fetched data (its taint), said under the data
const outputUntrusted = computed(() => !!shownNode.value && taintOf(shownNode.value.data.def) === "untrusted")
// The pane floats over the canvas on a narrow window (an overlay or a sheet): it then carries its one Close, since
// ResizablePane draws a bar with Close over the left pane only.
const floating = computed(() => {
	const state = ws.rightState?.value
	return state === "overlay" || state === "sheet"
})
// In the block's header when a block is on screen (board
// A8), else at the end of the tab row (no block selected, the Run log, the Build tabs). Both carry `rb-float-close`,
// the class ResizablePane gives focus to as the pane opens over the canvas.
const headClose = computed(() => floating.value && mode.value === "run" && runTab.value === "results" && !!shownNode.value)
const rowClose = computed(() => floating.value && !headClose.value)
const closeLabel = computed(() => (mode.value === "build" ? "Close Settings" : "Close Data"))

function step(dir: 1 | -1) {
	selectedId.value = stepFrom(runOrderIds.value, shownId.value, dir)
	dataPinnedId.value = null
}
// SB-15: Check in Shuffle and Skip sit on the block's recovery card in the Run pane: select the block and show it
// (selectRecoveryBlock); an older context only reveals the Build pane.
function openRecoveryCard(id: string) {
	if (ctx.selectRecoveryBlock) ctx.selectRecoveryBlock(id)
	else ws.reveal("left")
}
function togglePin() {
	dataPinnedId.value = pinned.value ? null : shownId.value
}
</script>

<style scoped lang="scss">
.rb-data { flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; }

/* the pane's two tabs (Block | Playbook in Build, Block | Run log in Run): one row (console.scss .rbc-tabs), a quiet
   note after them, the pane's Maximize and fold control at its end */
.rb-data-modehead {
	flex-wrap: nowrap;
	.rb-data-modetab--off { opacity: 0.45; }
	.rb-data-modenote { text-align: right; overflow-wrap: anywhere; }
	:deep(.rb-pane-fold) { flex: none; margin-left: -8px; }
}
.rb-data-tools { display: inline-flex; align-items: center; gap: 2px; flex: none; margin-left: -10px; }

/* the block's header (console.scss .rbc-ph): the name reads in full, wrapping; the tag, Close and the tools never shrink */
.rb-data-head {
	padding-block: 8px;
	.rb-data-which { display: flex; flex-direction: column; gap: 1px; }
	.rb-data-side { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; flex: none; }
	.rb-data-side-top { display: flex; align-items: center; gap: 4px; }
	.rb-data-tools { gap: 0; margin: 0 -5px 0 0; }
	.rb-data-status, .rb-data-notrun { align-self: center; flex: none; }
	/* the shared status chip, at the Console tag's metrics (console.scss .rbc-tag) */
	.rb-data-status { min-height: 20px; padding: 1px 7px; border-radius: var(--rb-rs); font-weight: 500; line-height: 1.3; }
}

.rb-data-pane {
	flex: 1; min-height: 0; min-width: 0; display: flex; flex-direction: column; overflow-y: auto;
	scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent;
}
.rb-data-block { overflow: hidden; /* rb-clip: the block's views scroll inside the pane; no text is cut */ }

.rb-data-body { padding: 12px; min-width: 0; overflow-y: auto; height: 100%; scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent; }
.rb-data-block .rb-data-body { flex: 1 1 auto; min-height: 0; height: auto; }
.rb-data-empty {
	display: flex; flex-direction: column; align-items: center; gap: 10px; padding: 32px 16px; text-align: center;
	color: var(--rb-fg-2); font-size: 13px; line-height: 1.45;
	p { margin: 0; }
	.rb-data-empty-i { color: var(--rb-fg-3); }
}
</style>
