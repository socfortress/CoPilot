<template>
	<div class="rb-data">
		<div class="rb-data-head">
			<!-- the Data pane's fold control, first in this header row so it never covers the block's name (DE-1) -->
			<PaneFoldButton />
			<div class="rb-data-which">
				<span class="rb-data-name">{{ shownNode ? shownName : "No block selected" }}</span>
				<!-- DE-9: the block's status in the shared vocabulary (resultStatusView: icon + word + tone). DE-3: a dry run's
				     executed block reads "Would run" (info), never a green "OK"; SB-15: a Shuffle block waiting for a User Input
				     answer, or a read stopped at one, reads its own word with its icon, in the warning tone -->
				<StatusChip v-if="headStatus" class="rb-data-status" :view="headStatus" data-testid="rb-data-status" />
			</div>
			<div class="rb-data-tools">
				<button
					class="rb-data-btn"
					title="Previous block (run order)"
					aria-label="Previous block (run order)"
					:disabled="!runOrderIds.length"
					@click="step(-1)"
				>
					<Icon name="carbon:chevron-left" :size="15" />
				</button>
				<button
					class="rb-data-btn"
					title="Next block (run order)"
					aria-label="Next block (run order)"
					:disabled="!runOrderIds.length"
					@click="step(1)"
				>
					<Icon name="carbon:chevron-right" :size="15" />
				</button>
				<button
					class="rb-data-btn"
					:class="{ on: pinned }"
					:title="pinned ? 'Unpin this block' : 'Pin this block'"
					:aria-label="pinned ? 'Unpin this block' : 'Pin this block'"
					@click="togglePin"
				>
					<Icon :name="pinned ? 'carbon:pin-filled' : 'carbon:pin'" :size="15" />
				</button>
				<!-- RB-41: where focus goes as the pane is maximized or restored with focus stranded (ResizablePane) -->
				<button
					class="rb-data-btn"
					data-rb-cover-focus
					:class="{ on: ws.maximized.value }"
					:disabled="!ws.canMaximize.value"
					:title="ws.maximized.value ? 'Restore the Data pane (Esc)' : 'Maximize over the canvas'"
					:aria-label="ws.maximized.value ? 'Restore the Data pane (Esc)' : 'Maximize over the canvas'"
					@click="ws.toggleMaximize()"
				>
					<Icon :name="ws.maximized.value ? 'carbon:minimize' : 'carbon:maximize'" :size="15" />
				</button>
			</div>
		</div>

		<n-tabs v-model:value="dataTab" type="line" size="small" class="rb-data-tabs">
			<n-tab-pane name="results" tab="Block results">
				<div class="rb-data-body">
					<template v-if="shownNode && shownNode.data.result">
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
						<ResultViewer
							:key="shownNode.id"
							:result="shownNode.data.result"
							:node-id="shownNode.id"
							:label="shownName || shownNode.id"
							:block-labels="nodeLabels"
							:node-type="shownNode.data.def.type"
							:shuffle-summary-shown="isShuffleType(shownNode.data.def.type)"
						/>
					</template>
					<div v-else class="rb-data-empty">
						<Icon name="carbon:data-view-alt" :size="30" class="opacity-40" />
						<p>
							{{
								shownNode
									? NO_RESULTS_TEXT
									: "Select a block to see its results."
							}}
						</p>
					</div>
				</div>
			</n-tab-pane>
			<n-tab-pane name="logs" tab="Logs">
				<div class="rb-data-body">
					<DebuggerPanel variant="logs" />
				</div>
			</n-tab-pane>
			<n-tab-pane name="debugger" tab="Debugger">
				<div class="rb-data-body">
					<DebuggerPanel />
				</div>
			</n-tab-pane>
		</n-tabs>
	</div>
</template>

<script setup lang="ts">
// The Data pane (SOAR_BUILDER_DESIGN.md section 2.4): the right pane of the editor. Block results shows the
// selected (or pinned) block's result in full; Logs shows the run timeline; Debugger shows the run id and
// progress (the step-through controls land in D16). ◀ ▶ step through the blocks in run order, pin holds one
// block while the canvas selection moves, and Maximize overlays the Data pane on the canvas.
import { NTabPane, NTabs } from "naive-ui"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { resultStatusView } from "./blockView"
import DebuggerPanel from "./DebuggerPanel.vue"
import PaneFoldButton from "./PaneFoldButton.vue"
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
import { stepFrom } from "./workspace"

// dataTab and dataPinnedId live in the builder context, not here, so folding the pane to its rail (which
// unmounts this component) keeps the analyst's tab and pinned block. The Logs and Debugger tab bodies live in
// DebuggerPanel (D17), so this pane no longer reads the run nodes/progress directly.
// RB-24: only a run shows what a block returns; a dry run executes nothing, it shows whether each block would run.
const NO_RESULTS_TEXT =
	"No results yet. Run the playbook to see what this block returns; a dry run shows only whether each block would run, as it runs nothing."

const ctx = useBuilderContext()
const { nodes, selectedId, runOrderIds, nodeLabels, ws, dataTab, dataPinnedId } = ctx

// A pinned block is held while the canvas selection moves; otherwise the pane follows the selection.
const pinned = computed(() => dataPinnedId.value !== null)
const shownId = computed(() => dataPinnedId.value ?? selectedId.value)
const shownNode = computed(() => nodes.value.find(n => n.id === shownId.value) ?? null)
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

function step(dir: 1 | -1) {
	selectedId.value = stepFrom(runOrderIds.value, shownId.value, dir)
	dataPinnedId.value = null
}
// SB-15: Check in Shuffle and Skip sit on the block's recovery card in the Build pane: select the block and show it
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

.rb-data-head {
	display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-shrink: 0; padding: 8px 12px;
	border-bottom: 1px solid var(--rb-line);
	.rb-data-which { flex: 1 1 auto; display: flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0; }
	.rb-data-name { min-width: 0; overflow-wrap: anywhere; font-size: 13px; font-weight: 600; }
	.rb-data-tools { display: flex; align-items: center; gap: 2px; flex-shrink: 0; }
	.rb-data-btn {
		display: flex; align-items: center; justify-content: center; width: 26px; height: 26px; border: none;
		border-radius: 6px; background: transparent; color: var(--rb-fg-2); cursor: pointer;
		&:hover:not(:disabled) { background: var(--rb-hover); color: var(--primary-color); }
		&.on { color: var(--primary-color); }
		&:disabled { opacity: 0.4; cursor: default; }
		&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
	}
}

.rb-data-tabs { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.rb-data-tabs :deep(.n-tabs-nav) { padding: 0 12px; flex-shrink: 0; }
.rb-data-tabs :deep(.n-tab-pane) { padding: 0; flex: 1; min-height: 0; }
.rb-data-tabs :deep(.n-tabs-pane-wrapper) { flex: 1; min-height: 0; }

.rb-data-body { padding: 12px 14px; min-width: 0; overflow-y: auto; height: 100%; }
.rb-data-empty {
	display: flex; flex-direction: column; align-items: center; gap: 10px; padding: 32px 10px; text-align: center;
	color: var(--rb-fg-2); font-size: 13px;
}
</style>
