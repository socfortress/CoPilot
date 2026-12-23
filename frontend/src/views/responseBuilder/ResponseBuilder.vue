<template>
	<div ref="rootRef" class="rb rb-scope" :style="footerSafeStyle">
		<TopBar />

		<div class="rb-stage">
			<!-- the editor stays mounted (hidden, never display: none) under the Apps page and the approvals queue, so the canvas keeps its size -->
			<div ref="bodyRef" class="rb-body" :class="{ covered: pageCovered }" :inert="editorCovered || undefined">
				<!-- Build pane (left): Add block / Configure (SOAR section 2.2) -->
				<!-- the left pane follows the mode: the catalogue in Build, the run (inputs, launch, timeline) in Run -->
				<ResizablePane
					side="left"
					:pane="ws.left"
					:state="ws.leftState.value"
					:ws
					:covered="cover.coveredRail === 'left'"
					:inert="runExpandedOn || undefined"
					:icon="mode === 'build' ? 'carbon:add-alt' : 'carbon:play-filled-alt'"
					:label="mode === 'build' ? 'Blocks' : 'Run'"
				>
					<BuildPane v-if="mode === 'build'" />
					<RunPane v-else />
				</ResizablePane>

				<!-- Canvas. RB-41: inert while a sheet or the maximized Data pane hides it, so its blocks leave the Tab order -->
				<section
					class="rb-canvas"
					:inert="cover.canvas || runExpandedOn || undefined"
					:class="{ 'is-drop-target': dropDepth > 0, 'rb-canvas--empty': !nodes.length, 'rb-animating': animating, 'rb-canvas--readonly': canvasReadOnly }"
					@dragenter="onCanvasDragEnter"
					@dragover="onCanvasDragOver"
					@dragleave="onCanvasDragLeave"
					@drop="onCanvasDrop"
				>
					<!-- RB-40: these replace Vue Flow's own key descriptions, which describe the wrong keys (the builder owns the arrows
					     and Enter on a block, and Delete never removes a connection); blocks and connections point at them through
					     domAttributes (useBuilder's flowNodes / flowEdges) -->
					<div :id="CANVAS_BLOCK_KEYS_ID" hidden data-testid="rb-canvas-block-keys">{{ CANVAS_BLOCK_KEYS }}</div>
					<div :id="CANVAS_EDGE_KEYS_ID" hidden data-testid="rb-canvas-edge-keys">{{ CANVAS_EDGE_KEYS }}</div>
					<div :id="CANVAS_TERMINAL_KEYS_ID" hidden data-testid="rb-canvas-terminal-keys">{{ CANVAS_TERMINAL_KEYS }}</div>
					<!-- PB-11: Vue Flow's own delete key is off. It listens on the whole document and would delete a selected block while a
					     side-panel or modal button has the focus, skipping the builder's delete path (which clears the bindings that read it).
					     The builder's own handler (useBuilder.ts onKeydown) deletes blocks and connections, and is off while the Apps page,
					     the approvals queue, a sheet or the maximized Data pane covers the canvas -->
					<VueFlow
						v-model:nodes="flowNodes"
						v-model:edges="flowEdges"
						:default-viewport="{ zoom: 0.9 }"
						:min-zoom="0.3"
						:max-zoom="1.8"
						:delete-key-code="null"
						:nodes-draggable="!canvasReadOnly"
						:nodes-connectable="!canvasReadOnly"
						:multi-selection-key-code="['Meta', 'Control']"
						:is-valid-connection="connectionCheck"
						:style="canvasVars"
						fit-view-on-init
						@pane-ready="onPaneReady"
						@nodes-initialized="onNodesInitialized"
						@nodes-change="onNodesChange"
						@node-click="onNodeClick"
						@node-double-click="onNodeDoubleClick"
						@pane-click="selectedId = null"
						@connect="onConnect"
						@connect-start="onConnectStart"
						@connect-end="onConnectEnd"
					>
						<template #node-playbook="nodeProps">
							<PlaybookNode
								v-bind="nodeProps"
								:selected="nodeProps.id === selectedId || !!nodeProps.selected"
								:node-labels
								:entities
								:playbook-names
								:direction="layoutDirection"
								:zoom="cardZoom"
								:pulse="nodeProps.id === pulseId"
								:issue="issueMarks.get(nodeProps.id) ?? null"
								:shuffle-runs-blocked
								@add-after="openBlockMenu"
								@open-config="openBlockDecision"
								@view-results="openBlockResults"
							/>
						</template>
						<template #node-terminal="nodeProps">
							<TerminalNode
								v-bind="nodeProps"
								:selected="nodeProps.id === selectedId"
								:view="terminalViews[nodeProps.id]"
								:direction="layoutDirection"
								:zoom="cardZoom"
								@add-after="openBlockMenu"
							/>
						</template>
						<template #edge-playbook="edgeProps">
							<PlaybookEdge
								v-bind="edgeProps"
								:run-state="edgeRunStates[edgeProps.id] ?? null"
								:idle="liveRunOnCanvas"
								:zoom="cardZoom"
								:on-delete="removeEdgeById"
								:on-insert="openEdgeMenu"
							/>
						</template>
						<template #edge-spine="edgeProps">
							<SpineEdge v-bind="edgeProps" :run-state="spineStateOf(edgeProps)" :zoom="cardZoom" />
						</template>
						<!-- the dot grid: 1px dots every 16px of the screen at every zoom (it moves with the canvas) -->
						<Background :gap="16 / canvasZoom" :size="2 / canvasZoom" />
						<CanvasToolbar />
					</VueFlow>
					<!-- Run reads the graph: nothing on it can be moved, added or deleted until Build -->
					<span v-if="canvasReadOnly && nodes.length" class="rbc-tag rb-canvas-readonly" data-testid="rb-canvas-readonly">
						<Icon name="carbon:locked" :size="12" />
						{{ runUnderWay ? "Read-only while running" : "Read-only in Run" }}
					</span>

					<!-- RB-30: a playbook, template or run being opened waits for the block library: said, never a silent click -->
					<div v-if="blockLibraryLoading" class="rb-canvas-loading" role="status" data-testid="rb-block-library-loading">
						<Icon name="carbon:renew" :size="14" />
						<span>Waiting for the block library to load</span>
					</div>

					<!-- RB-30: a reopened run none of whose blocks this CoPilot can draw: the run is evidence, never a blank page to build on -->
					<div v-if="!nodes.length && replayRunId" class="rb-canvas-empty" data-testid="rb-run-undrawable">
						<Icon name="carbon:warning-alt" :size="28" class="rb-canvas-empty-icon" />
						<p>This CoPilot can't draw any of run {{ visibleText(replayRunId) }}'s blocks. Its run log lists every one.</p>
						<div class="rb-canvas-empty-actions">
							<button type="button" class="rbc-btn rbc-btn--pri rb-canvas-empty-btn" @click="openDebugger">
								<Icon name="carbon:debug" :size="14" />
								Open the run log
							</button>
							<button type="button" class="rbc-btn rbc-btn--ter rb-canvas-empty-btn" @click="editAsNewPlaybook">
								<Icon name="carbon:edit" :size="14" />
								Edit as new playbook
							</button>
						</div>
					</div>

					<!-- the empty state sits over the Start → End anchors: non-interactive except its two buttons -->
					<div v-else-if="!nodes.length" class="rb-canvas-empty">
						<Icon name="carbon:flow" :size="28" class="rb-canvas-empty-icon" />
						<p>Build a response: add your first block, or start from a template.</p>
						<div class="rb-canvas-empty-actions">
							<button type="button" class="rbc-btn rbc-btn--pri rb-canvas-empty-btn" @click="addFirstBlock">
								<Icon name="carbon:add-alt" :size="14" />
								Add your first block
							</button>
							<button type="button" class="rbc-btn rbc-btn--ter rb-canvas-empty-btn" @click="openLibrary">
								<Icon name="carbon:catalog" :size="14" />
								Start from a template
							</button>
						</div>
					</div>
				</section>

				<!-- Data pane (right): Block results / Logs / Debugger (SOAR section 2.4) -->
				<ResizablePane
					side="right"
					:pane="ws.right"
					:state="ws.rightState.value"
					:ws
					:covered="cover.coveredRail === 'right'"
					:inert="runExpandedOn || undefined"
					:icon="mode === 'build' ? 'carbon:settings-adjust' : 'carbon:data-view-alt'"
					:label="mode === 'build' ? 'Settings' : 'Data'"
				>
					<DataPanel />
				</ResizablePane>

				<!-- RB-41: the scrim over what a sheet leaves of the stage; a click closes the sheet (overlays have none: DE-5b) -->
				<!-- Run, expanded: the run as a page over the whole body (its summary, its steps, the flow map) -->
				<RunExpanded v-if="runExpandedOn" class="rb-runx-view" />
				<div
					v-if="cover.scrim"
					class="rb-scrim"
					aria-hidden="true"
					data-testid="rb-scrim"
					:style="{ left: `${cover.scrimLeft}px` }"
					@click="closeCoveringSheet"
				/>
			</div>

			<!-- D11: the floating block menu, opened by a block's "+" or by releasing a connection drag on empty canvas -->
			<BlockMenu v-if="blockMenu" :items="blockMenuItems" :x="blockMenu.x" :y="blockMenu.y" @select="chooseBlock" @close="closeBlockMenu" />

			<!-- the Apps page (?view=apps): every app and each action's documentation (section 2.6) -->
			<AppsPage
				v-if="appsView"
				class="rb-apps-view"
				:catalog="cat"
				:app-id="apps.state.value.app"
				:action="apps.state.value.action"
				:add-after-label
				@open-app="apps.setApp"
				@open-action="apps.setAction"
				@add="addFromApps"
				@use-datastore-key="useDatastoreKey"
				@open-run-inputs="openRunInputs"
			/>

			<!-- D38: the approvals queue (?view=approvals): every approval the caller can decide, across runs -->
			<!-- the approvals queue is a panel beside the editor (which stays in view, inert, behind a scrim) -->
			<div v-if="approvalsView" class="rb-approvals-scrim" aria-hidden="true" data-testid="rb-approvals-scrim" @click="apps.showEditor()" />
			<aside v-if="approvalsView" class="rb-approvals-drawer" aria-label="Approvals" data-testid="rb-approvals-drawer">
				<ApprovalsQueue>
					<!-- the panel's close button sits in its title row, after Refresh -->
					<template #close>
						<button
							type="button"
							class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-approvals-close"
							aria-label="Close approvals"
							title="Close (Esc)"
							@click="apps.showEditor()"
						>
							<Icon name="carbon:close" :size="16" />
						</button>
					</template>
				</ApprovalsQueue>
			</aside>
			<!-- the library is the start page: pick a playbook, then build or run it -->
			<LibraryPanel />
		</div>

		<!-- D19: the keyboard-shortcut sheet (opened by "?") -->
		<ShortcutSheet v-model:show="shortcutSheetOpen" />

		<!-- §1.2 critical-asset confirmation: re-type the hostname before a change runs on a DC/server -->
		<n-modal
			v-model:show="criticalConfirmShow"
			preset="card"
			class="rb-scope"
			:style="{ maxWidth: '460px' }"
			title="Confirm a change on a critical asset"
		>
			<p :id="CRIT_TEXT_ID" class="rb-crit-text">
				<strong>{{ visibleText(critHost.name) }}</strong> is flagged a critical asset (e.g. a domain controller or server).
				Re-type its hostname to confirm this change action will run on it.
			</p>
			<!-- RB-40: the recorded name has whitespace around it, which the server ignores: shown marked, so the analyst
				knows to type the name without it -->
			<p v-if="critHasWs" :id="CRIT_WS_ID" class="rb-crit-ws" data-testid="rb-crit-ws">
				Its recorded name is
				<code class="rb-crit-recorded">{{ critHost.lead }}{{ visibleText(critHost.name) }}{{ critHost.trail }}</code>. The marked
				spaces or line breaks around it are ignored, so type it without them.
			</p>
			<n-input
				v-model:value="criticalTyped"
				size="small"
				placeholder="type the hostname"
				:input-props="{ 'aria-label': 'Re-type the hostname', 'aria-describedby': critDescribedBy }"
				@keyup.enter="confirmCritical"
			/>
			<template #footer>
				<div class="rb-crit-actions">
					<n-button size="small" tertiary @click="criticalConfirm = null">Cancel</n-button>
					<n-button size="small" type="error" :disabled="!criticalMatches" @click="confirmCritical">
						<template #icon><Icon name="carbon:warning-alt" :size="14" /></template>
						Confirm &amp; run
					</n-button>
				</div>
			</template>
		</n-modal>
	</div>
</template>

<script setup lang="ts">
// The Response Builder's layout shell: a top bar over a three-pane stage — the left pane, the canvas and the right
// pane — with the Apps page over it, the library drawer and the critical-asset modal. The two panes follow the
// mode: in Build the catalogue (BuildPane) and the inspector, in Run the run (RunPane) and its data. All state
// and behaviour live in createBuilder() (useBuilder.ts), provided here and read by the panes through
// useBuilderContext(); this file owns only the layout and the canvas, library and modal markup.
import { Background } from "@vue-flow/background"
import { VueFlow } from "@vue-flow/core"
import { NButton, NInput, NModal } from "naive-ui"
import { computed, onMounted, provide, ref, useId } from "vue"
import Icon from "@/components/common/Icon.vue"
import ApprovalsQueue from "@/components/responseBuilder/ApprovalsQueue.vue"
import AppsPage from "@/components/responseBuilder/AppsPage.vue"
import BlockMenu from "@/components/responseBuilder/BlockMenu.vue"
import BuildPane from "@/components/responseBuilder/BuildPane.vue"
import CanvasToolbar from "@/components/responseBuilder/CanvasToolbar.vue"
import DataPanel from "@/components/responseBuilder/DataPanel.vue"
import { spineRunState, START_ID } from "@/components/responseBuilder/graphView"
import LibraryPanel from "@/components/responseBuilder/LibraryPanel.vue"
import { canvasScale } from "@/components/responseBuilder/overlap"
import PlaybookEdge from "@/components/responseBuilder/PlaybookEdge.vue"
import PlaybookNode from "@/components/responseBuilder/PlaybookNode.vue"
import ResizablePane from "@/components/responseBuilder/ResizablePane.vue"
import RunExpanded from "@/components/responseBuilder/RunExpanded.vue"
import RunPane from "@/components/responseBuilder/RunPane.vue"
import { CANVAS_BLOCK_KEYS, CANVAS_BLOCK_KEYS_ID, CANVAS_EDGE_KEYS, CANVAS_EDGE_KEYS_ID, CANVAS_TERMINAL_KEYS, CANVAS_TERMINAL_KEYS_ID } from "@/components/responseBuilder/shortcuts"
import ShortcutSheet from "@/components/responseBuilder/ShortcutSheet.vue"
import { SHUFFLE_APP_ID } from "@/components/responseBuilder/shuffle"
import SpineEdge from "@/components/responseBuilder/SpineEdge.vue"
import TerminalNode from "@/components/responseBuilder/TerminalNode.vue"
import TopBar from "@/components/responseBuilder/TopBar.vue"
import { visibleText } from "@/components/responseBuilder/untrustedText"
import { floatCover } from "@/components/responseBuilder/workspace"
import { criticalHostView } from "./approvals"
import { useFooterSafeArea } from "./footerSafe"
import { BuilderKey, createBuilder } from "./useBuilder"
import "@vue-flow/core/dist/style.css"
import "@vue-flow/core/dist/theme-default.css"
import "@/components/responseBuilder/tokens.scss"
import "@/components/responseBuilder/console.scss"

const bodyRef = ref<HTMLElement | null>(null)
// DE-5c: the page ends above CoPilot's footer: its measured height (0 without one) is subtracted from the builder's
const rootRef = ref<HTMLElement | null>(null)
const footerPx = useFooterSafeArea(rootRef)
const footerSafeStyle = computed(() => ({ "--rb-footer-h": `${footerPx.value}px` }))
const b = createBuilder({ bodyRef })
provide(BuilderKey, b)
// RB-33: the critical-asset confirmation's box is named, and described by the sentence above it (the host and why)
const CRIT_TEXT_ID = `rb-crit-text-${useId()}`

// The canvas, library drawer and critical modal live in this shell, so their bindings are destructured here
// (every pane reads its own through useBuilderContext). PB-11: the VueFlow delete-key-code attribute is null (Vue Flow never
// deletes; the builder's own handler does), pinned by appsPageDeleteKey.spec.ts.
const {
	appsView,
	approvalsView,
	editorCovered,
	pageCovered,
	nodes,
	flowNodes,
	flowEdges,
	edgeRunStates,
	terminalViews,
	addFirstBlock,
	selectedId,
	onPaneReady,
	onNodesInitialized,
	onNodesChange,
	onNodeClick,
	onNodeDoubleClick,
	openBlockDecision,
	openBlockResults,
	onConnect,
	isValidConnection,
	onConnectStart,
	onConnectEnd,
	blockMenu,
	blockMenuItems,
	openBlockMenu,
	closeBlockMenu,
	chooseBlock,
	removeEdgeById,
	openEdgeMenu,
	dropDepth,
	onCanvasDragEnter,
	onCanvasDragLeave,
	onCanvasDragOver,
	onCanvasDrop,
	nodeLabels,
	entities,
	playbookNames,
	blockLibraryLoading,
	replayRunId,
	openDebugger,
	editAsNewPlaybook,
	layoutDirection,
	canvasZoom,
	cardZoom,
	animating,
	pulseId,
	issueMarks,
	ws,
	cat,
	apps,
	addAfterLabel,
	addFromApps,
	useDatastoreKey,
	openRunInputs,
	openLibrary,
	criticalConfirm,
	criticalConfirmShow,
	criticalTyped,
	criticalMatches,
	confirmCritical,
	shortcutSheetOpen,
	mode,
	canvasReadOnly,
	runExpanded
} = b

// An empty editor opens on the library (the start page); a playbook, a run or the Apps page in the URL stays as it is.
onMounted(() => {
	if (!nodes.value.length && !editorCovered.value) openLibrary()
})

// RB-41: what a floating pane covers (a sheet or the maximized Data pane: the canvas is inert behind it)
const cover = computed(() => floatCover(ws.leftState.value, ws.rightState.value))
// Run, expanded: a page over the editor body; the panes and the canvas under it leave the Tab order
const runExpandedOn = computed(() => mode.value === "run" && runExpanded.value)
function closeCoveringSheet() {
	const side = cover.value.scrim
	if (side) ws.collapse(side)
}

// RB-40: the recorded critical host split into the name to type and the whitespace the server strips (shown as markers,
// and read by the box's description when there is any)
const CRIT_WS_ID = `rb-crit-ws-${useId()}`
const critHost = computed(() => criticalHostView(criticalConfirm.value?.host ?? ""))
const critHasWs = computed(() => !!(critHost.value.lead || critHost.value.trail))
const critDescribedBy = computed(() => (critHasWs.value ? `${CRIT_TEXT_ID} ${CRIT_WS_ID}` : CRIT_TEXT_ID))

// SH4: Shuffle refusing the customer's runs, said on every Shuffle block card (placing stays allowed)
const shuffleRunsBlocked = computed(() => cat.model.value.apps.find(a => a.id === SHUFFLE_APP_ID)?.warning ?? null)

// The canvas's look. Below the Detail zoom what sits between the cards grows, so it reads as at 100% (--rb-cz, read by
// the canvas rules below; the cards, terminals and connections take the zoom themselves). In Run, the connections a
// live run has not reached step back, and the read-only tag says whether a run is under way.
const canvasVars = computed(() => ({ "--rb-cz": String(canvasScale(cardZoom.value)) }))
const liveRunOnCanvas = computed(() => canvasReadOnly.value && b.runNodes.value.length > 0 && b.runStatus.value?.dry_run !== true)
const runUnderWay = computed(() => b.running.value || b.runStatus.value?.status === "running" || b.runStatus.value?.status === "awaiting_approval")
// Vue Flow asks is-valid-connection about every edge it is handed (each time the edges are set again, as when a run's
// results arrive), not only about a connection being dragged, and drops the ones refused, writing the shorter list back
// through v-model. A run is shown as it was launched, so in Run nothing is refused here (its ports can't be connected
// anyway: nodes-connectable is off).
const ANY_CONNECTION = () => true
/** How the run on the canvas went through a Start / End connection, from the block it joins; null with no run on it (a dry run's lines stay as drawn). */
function spineStateOf(e: { source: string; target: string }) {
	if (!canvasReadOnly.value || !b.runNodes.value.length || b.runStatus.value?.dry_run === true) return null
	const fromStart = e.source === START_ID
	const block = nodes.value.find(n => n.id === (fromStart ? e.target : e.source))
	return spineRunState(fromStart ? "start" : "end", block?.data.result?.status)
}
const connectionCheck = computed(() => (canvasReadOnly.value ? ANY_CONNECTION : isValidConnection))
</script>

<style scoped lang="scss">
.rb {
	display: flex;
	flex-direction: column;
	/* DE-5c: the window less CoPilot's toolbar and its footer (measured, --rb-footer-h), so the canvas, its toolbar and
	   the cards always end above the footer instead of under it. The floor is low enough that a 1280x720 or 1366x768
	   laptop (about 460-520px left) still fits the window: the panes scroll inside, and a taller floor pushed the
	   canvas's foot and its toolbar below the window there */
	height: calc(100svh - var(--toolbar-height, 80px) - var(--rb-footer-h, 0px));
	min-height: 400px;
	color: var(--rb-fg);
	background: var(--rb-body);
	font-size: 13px;
}

/* the stage holds the editor and, over it, the Apps page */
.rb-stage { position: relative; display: flex; flex: 1; min-height: 0; min-width: 0; isolation: isolate; }
.rb-body { position: relative; display: flex; flex: 1; min-height: 0; min-width: 0; }
.rb-body.covered { visibility: hidden; }
.rb-apps-view { position: absolute; inset: 0; z-index: 10; }
/* over the canvas and the right pane, from the left pane's edge (its inline `left`) */
/* the expanded run is a page over the whole editor body (its own left column replaces the Run pane, inert under it) */
.rb-runx-view { position: absolute; inset: 0; z-index: 25; }
/* the approvals panel (board A6): 420px at the editor's right edge, full height, the rest dimmed (a click on it closes
   the panel). Its title row and tabs stay; its list scrolls (ApprovalsQueue). */
.rb-approvals-scrim { position: absolute; inset: 0; z-index: 20; background: color-mix(in srgb, var(--rb-body) 50%, transparent); }
.rb-approvals-drawer {
	position: absolute; top: 0; right: 0; bottom: 0; z-index: 21; width: min(420px, 100%);
	display: flex; flex-direction: column; min-height: 0;
	border-left: 1px solid var(--rb-line); background: var(--rb-raise); box-shadow: var(--rb-ov-shadow);
}
/* RB-41: under a sheet (z-index 20), over the canvas and the rails */
.rb-scrim { position: absolute; top: 0; right: 0; bottom: 0; z-index: 19; background: color-mix(in srgb, var(--rb-sunken) 40%, transparent); }

/* canvas */
/* the Console look's ground: the body plane under a 16px dot grid (Vue Flow's Background, below) */
.rb-canvas { position: relative; flex: 1; min-width: 0; background: var(--rb-body); }
.rb-canvas.is-drop-target { outline: 2px dashed var(--primary-color); outline-offset: -4px; }
/* Run reads the graph: the "+" of a block, and a connection's insert and delete buttons, are Build's */
.rb-canvas--readonly :deep(.pb-add),
.rb-canvas--readonly :deep(.tn-add),
.rb-canvas--readonly :deep(.pe-btn) { display: none; }
/* the read-only mark: console's tag (rbc-tag), at the canvas's bottom right, on the toolbar's row: at the top it
   covered a card's name as a playbook opened; on a solid ground, since cards pass under it */
.rb-canvas .rb-canvas-readonly {
	position: absolute; bottom: 18px; right: 12px; z-index: 5; pointer-events: none;
	background: linear-gradient(var(--rb-fill), var(--rb-fill)), var(--rb-body);
}
.rb-canvas :deep(.vue-flow__background pattern circle) { fill: var(--rb-dots); }
.rb-canvas-empty {
	position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%);
	max-width: min(420px, calc(100% - 32px));
	display: flex; flex-direction: column; align-items: center; justify-content: center;
	gap: 12px; pointer-events: none; color: var(--rb-fg-2); font-size: 13px; text-align: center;
	padding: 18px 22px; background: var(--rb-raise); border: 1px solid var(--rb-line);
	border-radius: var(--rb-r); box-shadow: var(--rb-ov-shadow);
}
.rb-canvas-empty p { margin: 0; line-height: 1.5; }
.rb-canvas-empty-icon { color: var(--rb-ink-primary); }
.rb-canvas-empty-actions { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; }
.rb-canvas-empty-btn { pointer-events: auto; }
.rb-canvas-loading {
	position: absolute;
	top: 12px;
	left: 50%;
	transform: translateX(-50%);
	z-index: 5;
	display: inline-flex;
	align-items: center;
	gap: 6px;
	padding: 4px 10px;
	border-radius: var(--rb-r);
	border: 1px solid var(--rb-hair);
	background: var(--rb-pane);
	color: var(--rb-fg-2);
	font-size: 12px;
	pointer-events: none;
}
/* a truly empty canvas shows only the "add your first block" card on the grid: hide the Start/End anchors
   and the dashed placeholder edge so none of them sits under the (viewport-centred) card — they all return
   the moment a block is added (nodes.length > 0) */
.rb-canvas--empty :deep(.vue-flow__node),
.rb-canvas--empty :deep(.vue-flow__edge) { display: none; }
/* D12: during an auto-arrange (and a flow-direction switch) the cards glide to their new spots for ~200ms,
   then fitView runs — rather than teleporting. Only while `animating` is on, so a drag is never animated. */
.rb-canvas.rb-animating :deep(.vue-flow__node) { transition: transform 0.2s ease; }
@media (prefers-reduced-motion: reduce) {
	.rb-canvas.rb-animating :deep(.vue-flow__node) { transition: none; }
}
/* the data links (Vue Flow's default edge, styled inline by graphView) keep their dashes; below the Detail zoom their line grows like every other connection's */
.rb-canvas :deep(.vue-flow__edge-default .vue-flow__edge-path) { stroke-width: calc(1px * var(--rb-cz, 1)) !important; }
/* a connection being dragged from a port: the edge ink, the weight of a drawn connection */
.rb-canvas :deep(.vue-flow__connection-path) { stroke: var(--rb-edge); stroke-width: calc(1.5px * var(--rb-cz, 1)); }
/* keyboard focus on a block or a terminal (Vue Flow's theme removes its outline) */
.rb-canvas :deep(.vue-flow__node:focus-visible .pb-node) { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.rb-canvas :deep(.vue-flow__node:focus-visible .tn-pill) { outline: 2px solid var(--primary-color); outline-offset: 2px; }
/* a terminal's details open on keyboard focus too (hover and selection: TerminalNode's own rules) */
.rb-canvas :deep(.vue-flow__node:focus-visible .tn-details) { display: flex; }
/* reveal the "+" (D11) when a block or the Start anchor has keyboard focus */
.rb-canvas :deep(.vue-flow__node:focus-visible .pb-add),
.rb-canvas :deep(.vue-flow__node:focus-visible .tn-add) { opacity: 1; pointer-events: auto; }

.rb-crit-text {
	font-size: 12.5px; line-height: 1.5; color: var(--rb-fg-2); margin: 0 0 10px; overflow-wrap: anywhere;
	strong { color: var(--rb-fg); font-family: var(--rb-mono); }
}
.rb-crit-ws { margin: 6px 0 0; font-size: 12px; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-crit-recorded { white-space: pre-wrap; overflow-wrap: anywhere; font-family: var(--rb-mono); }
.rb-crit-actions { display: flex; justify-content: flex-end; gap: 8px; }
</style>
