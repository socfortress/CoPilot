<template>
	<div ref="rootRef" class="rb rb-scope" :style="footerSafeStyle">
		<TopBar />

		<div class="rb-stage">
			<!-- the editor stays mounted (hidden, never display: none) under the Apps page and the approvals queue, so the canvas keeps its size -->
			<div ref="bodyRef" class="rb-body" :class="{ covered: editorCovered }" :inert="editorCovered || undefined">
				<!-- Build pane (left): Add block / Configure (SOAR section 2.2) -->
				<ResizablePane side="left" :pane="ws.left" :state="ws.leftState.value" :ws :covered="cover.coveredRail === 'left'" icon="carbon:add-alt" label="Build">
					<BuildPane />
				</ResizablePane>

				<!-- Canvas. RB-41: inert while a sheet or the maximized Data pane hides it, so its blocks leave the Tab order -->
				<section
					class="rb-canvas"
					:inert="cover.canvas || undefined"
					:class="{ 'is-drop-target': dropDepth > 0, 'rb-canvas--empty': !nodes.length, 'rb-animating': animating }"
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
						:multi-selection-key-code="['Meta', 'Control']"
						:is-valid-connection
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
						<!-- #1473: only the props a card declares. Vue Flow's whole nodeProps (position, measured size, z-index,
						     drag state) changes whenever it measures or moves a node, and a changed prop re-renders the card
						     (about 19 ms each): loading a 79-block playbook re-rendered every card 3 more times. -->
						<template #node-playbook="nodeProps">
							<PlaybookNode
								:id="nodeProps.id"
								:data="nodeProps.data"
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
								@open-config="openBlockConfig"
								@view-results="openBlockResults"
							/>
						</template>
						<template #node-terminal="nodeProps">
							<TerminalNode
								:id="nodeProps.id"
								:data="nodeProps.data"
								:selected="nodeProps.id === selectedId"
								:view="terminalViews[nodeProps.id]"
								:direction="layoutDirection"
								@add-after="openBlockMenu"
							/>
						</template>
						<template #edge-playbook="edgeProps">
							<!-- #1473: only the props an edge declares (as for the cards): Vue Flow's sourceNode and targetNode
							     change whenever a node is measured or moved, and the rest made Vue warn on every render. -->
							<PlaybookEdge
								:id="edgeProps.id"
								:source="edgeProps.source"
								:target="edgeProps.target"
								:source-x="edgeProps.sourceX"
								:source-y="edgeProps.sourceY"
								:target-x="edgeProps.targetX"
								:target-y="edgeProps.targetY"
								:source-position="edgeProps.sourcePosition"
								:target-position="edgeProps.targetPosition"
								:data="edgeProps.data"
								:selected="edgeProps.selected"
								:marker-end="edgeProps.markerEnd"
								:run-state="edgeRunStates[edgeProps.id] ?? null" :on-delete="removeEdgeById" :on-insert="openEdgeMenu"
							/>
						</template>
						<Background :gap="16" />
						<CanvasToolbar />
					</VueFlow>

					<!-- RB-30: a playbook, template or run being opened waits for the block library: said, never a silent click -->
					<div v-if="blockLibraryLoading" class="rb-canvas-loading" role="status" data-testid="rb-block-library-loading">
						<Icon name="carbon:renew" :size="14" />
						<span>Waiting for the block library to load</span>
					</div>

					<!-- RB-30: a reopened run none of whose blocks this CoPilot can draw: the run is evidence, never a blank page to build on -->
					<div v-if="!nodes.length && replayRunId" class="rb-canvas-empty" data-testid="rb-run-undrawable">
						<Icon name="carbon:warning-alt" :size="28" class="rb-canvas-empty-icon" />
						<p>This CoPilot can't draw any of run {{ visibleText(replayRunId) }}'s blocks. Its log in the Debugger lists every one.</p>
						<div class="rb-canvas-empty-actions">
							<n-button size="small" type="primary" class="rb-canvas-empty-btn" @click="openDebugger">
								<template #icon><Icon name="carbon:debug" :size="14" /></template>
								Open the Debugger
							</n-button>
							<n-button size="small" secondary class="rb-canvas-empty-btn" @click="editAsNewPlaybook">
								<template #icon><Icon name="carbon:edit" :size="14" /></template>
								Edit as new playbook
							</n-button>
						</div>
					</div>

					<!-- the empty state sits over the Start → End anchors: non-interactive except its two buttons -->
					<div v-else-if="!nodes.length" class="rb-canvas-empty">
						<Icon name="carbon:flow" :size="28" class="rb-canvas-empty-icon" />
						<p>Build a response: add your first block, or start from a template.</p>
						<div class="rb-canvas-empty-actions">
							<n-button size="small" type="primary" class="rb-canvas-empty-btn" @click="addFirstBlock">
								<template #icon><Icon name="carbon:add-alt" :size="14" /></template>
								Add your first block
							</n-button>
							<n-button size="small" secondary class="rb-canvas-empty-btn" @click="openLibrary">
								<template #icon><Icon name="carbon:catalog" :size="14" /></template>
								Start from a template
							</n-button>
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
					icon="carbon:data-view-alt"
					label="Data"
				>
					<DataPanel />
				</ResizablePane>

				<!-- RB-41: the scrim over what a sheet leaves of the stage; a click closes the sheet (overlays have none: DE-5b) -->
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
			<ApprovalsQueue v-if="approvalsView" class="rb-apps-view" />
		</div>

		<!-- saved-playbook library (D18): three-tab drawer -->
		<LibraryPanel />

		<!-- D18: playbook settings behind the top bar's gear -->
		<PlaybookSettings />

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
// The Response Builder's layout shell (D07): a top bar over a three-pane stage — the Build pane, the canvas
// and the Data pane — with the Apps page over it, the library drawer and the critical-asset modal. All state
// and behaviour live in createBuilder() (useBuilder.ts), provided here and read by the panes through
// useBuilderContext(); this file owns only the layout and the canvas, library and modal markup.
import { Background } from "@vue-flow/background"
import { VueFlow } from "@vue-flow/core"
import { NButton, NInput, NModal } from "naive-ui"
import { computed, provide, ref, useId } from "vue"
import Icon from "@/components/common/Icon.vue"
import ApprovalsQueue from "@/components/responseBuilder/ApprovalsQueue.vue"
import AppsPage from "@/components/responseBuilder/AppsPage.vue"
import BlockMenu from "@/components/responseBuilder/BlockMenu.vue"
import BuildPane from "@/components/responseBuilder/BuildPane.vue"
import CanvasToolbar from "@/components/responseBuilder/CanvasToolbar.vue"
import DataPanel from "@/components/responseBuilder/DataPanel.vue"
import LibraryPanel from "@/components/responseBuilder/LibraryPanel.vue"
import PlaybookEdge from "@/components/responseBuilder/PlaybookEdge.vue"
import PlaybookNode from "@/components/responseBuilder/PlaybookNode.vue"
import PlaybookSettings from "@/components/responseBuilder/PlaybookSettings.vue"
import ResizablePane from "@/components/responseBuilder/ResizablePane.vue"
import { CANVAS_BLOCK_KEYS, CANVAS_BLOCK_KEYS_ID, CANVAS_EDGE_KEYS, CANVAS_EDGE_KEYS_ID, CANVAS_TERMINAL_KEYS, CANVAS_TERMINAL_KEYS_ID } from "@/components/responseBuilder/shortcuts"
import ShortcutSheet from "@/components/responseBuilder/ShortcutSheet.vue"
import { SHUFFLE_APP_ID } from "@/components/responseBuilder/shuffle"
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
	openBlockConfig,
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
	shortcutSheetOpen
} = b

// RB-41: what a floating pane covers (a sheet or the maximized Data pane: the canvas is inert behind it)
const cover = computed(() => floatCover(ws.leftState.value, ws.rightState.value))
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
}

/* the stage holds the editor and, over it, the Apps page */
.rb-stage { position: relative; display: flex; flex: 1; min-height: 0; min-width: 0; isolation: isolate; }
.rb-body { position: relative; display: flex; flex: 1; min-height: 0; min-width: 0; }
.rb-body.covered { visibility: hidden; }
.rb-apps-view { position: absolute; inset: 0; z-index: 10; }
/* RB-41: under a sheet (z-index 20), over the canvas and the rails */
.rb-scrim { position: absolute; top: 0; right: 0; bottom: 0; z-index: 19; background: color-mix(in srgb, var(--rb-sunken) 40%, transparent); }

/* canvas */
.rb-canvas { position: relative; flex: 1; min-width: 0; background: var(--rb-canvas); }
.rb-canvas.is-drop-target { outline: 2px dashed var(--primary-color); outline-offset: -4px; }
.rb-canvas :deep(.vue-flow__background pattern circle) { fill: var(--rb-dots); }
.rb-canvas-empty {
	position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%);
	max-width: min(420px, calc(100% - 32px));
	display: flex; flex-direction: column; align-items: center; justify-content: center;
	gap: 12px; pointer-events: none; color: var(--rb-fg-2); font-size: 13px; text-align: center;
	padding: 18px 22px; background: var(--rb-surface); border: 1px solid var(--rb-line);
	border-radius: 14px; box-shadow: var(--rb-menu-shadow);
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
	padding: 4px 12px;
	border-radius: 12px;
	border: 1px solid var(--rb-line);
	background: var(--rb-surface);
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
/* keyboard focus on a block (Vue Flow's theme removes its outline) */
.rb-canvas :deep(.vue-flow__node:focus-visible .pb-node) { outline: 2px solid var(--primary-color); outline-offset: 2px; }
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
