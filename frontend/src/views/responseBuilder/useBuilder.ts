// The Response Builder's whole state and behaviour (D07): lifted verbatim out of ResponseBuilder.vue so the
// view is a thin three-pane layout shell (SOAR_BUILDER_DESIGN.md sections 2.1–2.7). createBuilder() runs
// during the shell's setup, provides the result through BuilderKey, and the panes (TopBar, BuildPane,
// BlockConfig, DataPanel) read it with useBuilderContext(). Every value is exposed as its ref / computed /
// reactive (never unwrapped), so provide/inject keeps reactivity and each pane destructures at the top level
// of its own <script setup> for template auto-unwrap.
import type { NodeChange, VueFlowStore } from "@vue-flow/core"
import type { DialogReactive, MessageReactive } from "naive-ui"
import type { InjectionKey, Ref } from "vue"
import type { SummaryRunState } from "./summaryPost"
import type { ApprovalAttempt, ApprovalNotice } from "@/components/responseBuilder/approvalCard"
import type { BlockMenuItem } from "@/components/responseBuilder/blockMenu"
import type { CatalogEntry } from "@/components/responseBuilder/catalog"
import type { DetachedBlock, DroppedBlock } from "@/components/responseBuilder/droppedBlocks"
import type { A11yAttrs } from "@/components/responseBuilder/edgeRouting"
import type { DerivedEdge, LayoutDirection, SpineEdge, TerminalView } from "@/components/responseBuilder/graphView"
import type { Box } from "@/components/responseBuilder/overlap"
import type { RunSnapshot } from "@/components/responseBuilder/runLog"
import type { RunUnavailableNotice } from "@/components/responseBuilder/runState"
import type { InnerRow } from "@/components/responseBuilder/subplaybookRuns"
import type { AddWhere, BuilderNode } from "@/components/responseBuilder/useBlockPlacement"
import type { ServerIssueRecord } from "@/components/responseBuilder/validationIssues"
import type { BuilderMode, InspectorTab, PaneSide } from "@/components/responseBuilder/workspace"
import type {
	AlertContext,
	CatalogArtifact,
	CatalogParam,
	CopilotActionItem,
	CopilotActionParam,
	NodeIssueMark,
	PlaybookApprovalItem,
	PlaybookDetail,
	PlaybookGraphEdge,
	PlaybookInUseParent,
	PlaybookNodeInputDef,
	PlaybookNodeRef,
	PlaybookNodeRun,
	PlaybookNodeType,
	PlaybookRunContext,
	PlaybookRunStatusResponse,
	PlaybookSettleOutcome,
	PlaybookSource,
	PlaybookSummary,
	PlaybookSummaryPosted,
	ShuffleUsecaseTemplate
} from "@/types/playbooks.d"
import { MarkerType } from "@vue-flow/core"
import { refDebounced, useElementSize, useWindowSize } from "@vueuse/core"
import { NButton, useDialog, useMessage } from "naive-ui"
import { nanoid } from "nanoid"
import { computed, h, inject, nextTick, onBeforeMount, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from "vue"
import { onBeforeRouteLeave, useRoute, useRouter } from "vue-router"
import Api from "@/api"
import { collectorNames, endpointHostOs } from "@/components/responseBuilder/alertAssets"
import { FINGERPRINT_RE, isShuffleWaitCode, runModeChanged } from "@/components/responseBuilder/approvalCard"
import { approveConfirm, criticalHost, hostTarget, runApprovalItem } from "@/components/responseBuilder/approvalsQueue"
import { useAppsRoute } from "@/components/responseBuilder/appsRoute"
import { BLOCK_MENU_ROWS } from "@/components/responseBuilder/blockMenu"
import {
	assignNames,
	autoNameFor,
	BLOCK_NOTES_MAX,
	cleanBlockName as cleanName,
	cleanBlockNotes as cleanNotes,
	clearCustomName,
	isBlockName,
	nameCustomOnLoad,
	namesTaken,
	renameBlock,
	reslugAutoName,
	untrustedSourceRows,
	validName
} from "@/components/responseBuilder/blockNames"
import {
	bindingText,
	CARD_BOX,
	freeSpot,
	IDENTIFIER_INPUT,
	isoMs,
	own,
	paramEntries,
	sameRecord
} from "@/components/responseBuilder/blockView"
import { FIT_DEADLINE_MS, FIT_MAX_ZOOM, FIT_PADDING, fitNodes, READABLE_FIT_ZOOM, visibleInsets } from "@/components/responseBuilder/canvasFit"
import { actionDefaultParams, actionParamsJson, applyPreset, veloParamsJson } from "@/components/responseBuilder/catalog"
import { descendantsOf } from "@/components/responseBuilder/datapaths"
import { detachFromDropped, droppedLoadToast, droppedRunToast, droppedSaveConfirm, splitLoadable, unloadedRefusal } from "@/components/responseBuilder/droppedBlocks"
import { branchFor, connectionRefusal, edgeAriaLabel, edgePayload, FAILURE_BRANCH, normalizeBranch, rewireThroughNode, withA11y } from "@/components/responseBuilder/edgeRouting"
import { edgeOutcomes, edgeTakenInRun, isDeepMetaPath, isMetaPath } from "@/components/responseBuilder/failurePaths"
import { clearedToast, duplicateBlockData, removeBlocks } from "@/components/responseBuilder/graphOps"
import {
	deleteKeyTargets,
	END_ID,
	flowEdgesFor,
	isTerminalId,
	isVirtualEdge,
	leftViewFor,
	placeTerminals,
	runOutcomeText,
	spineEdges,
	START_ID,
	startInputRows,
	stripVirtual
} from "@/components/responseBuilder/graphView"
import { cloneGraph, createHistory, restoreGraph, snapshotKey } from "@/components/responseBuilder/history"
import InUseNotice from "@/components/responseBuilder/InUseNotice.vue"
import { arrange } from "@/components/responseBuilder/layout"
import { deleteConfirmText, inUseFromError } from "@/components/responseBuilder/libraryErrors"
import { optionalKeys, withDefault, withOptional } from "@/components/responseBuilder/optionalBindings"
import { COMPACT_ZOOM, MAX_RESOLVE_PASSES, mergeBoxes, OVERLAP_MARGIN, resolveMode, sameViewport, spreadMeasured } from "@/components/responseBuilder/overlap"
import { buildClipboard, clearClipboard, effectiveSelection, getClipboard, remapClipboard, setClipboard } from "@/components/responseBuilder/paste"
import {
	builderSnapshot,
	canvasPositions,
	isSavedNonTemplate,
	launchIdentity,
	playbookIssues,
	savedGraphOf,
	savedSnapshot,
	sourceLabel
} from "@/components/responseBuilder/playbookIdentity"
import { diffRun, viewedRunEntities } from "@/components/responseBuilder/runLog"
import { cancelConfirm, cancelledToast, cancelPreview, nextLockExpiry, recoveryKind, settleConfirm } from "@/components/responseBuilder/runRecovery"
import {
	CHANGE_NODE_TYPES,
	DECISION_SETTLE_POLLS,
	FOLLOW_UP_POLL_MS,
	inFlight,
	MAX_POLL_FAILURES,
	pollDelay,
	pollRetryDelay,
	pollVerdict,
	runUnavailableNotice as readRunUnavailable,
	runBanners,
	runDoneView,
	WAITING_POLL_MS,
	waitingOnPerson
} from "@/components/responseBuilder/runState"
import { stepOrder } from "@/components/responseBuilder/runSteps"
import { canDeletePlaybook as canDeletePlaybookOf, canUpdateInPlace as canUpdateInPlaceOf, initialSaveScope, scopeOptions as scopeOptionsOf } from "@/components/responseBuilder/saveScope"
import { CANVAS_BLOCK_KEYS_ID, CANVAS_EDGE_KEYS_ID, CANVAS_EDIT_SHORTCUTS, CANVAS_TERMINAL_KEYS_ID, claims, focusKind, resolveShortcut } from "@/components/responseBuilder/shortcuts"
import {
	CANT_TELL_YET,
	isOrgUnconfirmed,
	resolveShuffleScope,
	sharedOrgRefusal,
	SHUFFLE_CUSTOMER_DEBOUNCE_MS,
	SHUFFLE_DATASTORE_TYPE,
	shuffleOutcomeRecord
} from "@/components/responseBuilder/shuffle"
import { stripBlankValueArg } from "@/components/responseBuilder/shuffleCategories"
import { datastoreKeyUse, useKeyBindings } from "@/components/responseBuilder/shuffleDatastoreBrowse"
import { foreachRefusal, isLoopedLogic } from "@/components/responseBuilder/shuffleForeach"
import { USECASE_ID_PREFIX } from "@/components/responseBuilder/shuffleUsecases"
import { isShuffleWaiting } from "@/components/responseBuilder/shuffleWaiting"
import {
	canvasBlockFor,
	deferredSkipIds,
	emptySubResult,
	gatherInnerRuns,
	innerLabel,
	innerRows,
	isRollup,
	logRowLabel,
	outerBlockId,
	outerNamesOf,
	promptOptionsOf,
	promptQuestionOf,
	rollupResult,
	rowsAsShown,
	runDependencies,
	runProgressOf
} from "@/components/responseBuilder/subplaybookRuns"
import { templateMatches } from "@/components/responseBuilder/templateGroups"
import { visibleText } from "@/components/responseBuilder/untrustedText"
import { CANVAS_TOOLBAR_SAFE, outsideView, paneCover, panToReveal, REVEAL_MARGIN, useBlockPlacement } from "@/components/responseBuilder/useBlockPlacement"
import { useCatalog } from "@/components/responseBuilder/useCatalog"
import { useWorkspace } from "@/components/responseBuilder/useWorkspace"
import {
	afterLaunchAnswer,
	carryWarnings,
	checkedElsewhere,
	checkedElsewhereText,
	checkState,
	contextKey,
	contextTargetText,
	issueBasis,
	issuesFromError,
	issueTally,
	launchWarnings,
	launchWarningsText,
	liveServerIssues,
	mergeIssues,
	nodeIssueMarks,
	parseServerIssues,
	sameMarks
} from "@/components/responseBuilder/validationIssues"
import { blastChips, escapeAction, floatCover, ignoresEscape, layerOwnsEscape, runOrder, topBanners } from "@/components/responseBuilder/workspace"
import { useCustomerOptions } from "@/composables/useCustomerOptions"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter"
import { useAuthStore } from "@/stores/auth"
import { classifyApproveRefusal, confirmSelfApprove, HOLDER_RUN_RE, hostnameConfirmed, promptRefusalNotice, readApproveRefusal, serverStrip } from "./approvals"
import { askDecisionReason } from "./decisionConfirm"
import { apiErrorText, confirmSummaryPost, summaryButtonState, summaryButtonText, summaryPostedTitle } from "./summaryPost"
import { visible as pageVisible, useApprovalsQueue } from "./useApprovalsQueue"
import { useRunHistory } from "./useRunHistory"

// D19: the auth stores whose logout already clears the block clipboard (one hook per store, whatever the
// number of builder mounts; detached, so it still runs after the builder has unmounted).
const clipboardLogoutHooked = new WeakSet<object>()

// A block on the canvas (its shape lives with the code that places it).
export type FlowNode = BuilderNode

// An edge; `branch` ("true"/"false") is the single source of truth for a Decision's path (top-level, as D04
// stored it and the backend reads it). `brandEdge` sets the rest for the canvas: `type: "playbook"` routes it
// to PlaybookEdge.vue (which draws the arrow and the True/False pill), `sourceHandle` attaches a branch edge
// to the Decision's matching handle, and `data.branch` is what the custom edge renders. The launch/save
// mapping projects only {source,target,branch}, so these extra fields never reach the backend.
/** SB-3: the answer of a check in Shuffle, kept beside its block while the block is as it was read (run, status, attempt). */
export interface ShuffleCheckNote {
	runId: string
	status: string
	attempt: number
	/**
	 * The block's error text and whether it carried Shuffle's settled outcome when stamped: a settle to a failure keeps
	 * the status and attempt but changes these, so a note stamped before it disappears with it.
	 */
	error: string
	settled: boolean
	text: string
	tone: "info" | "warning" | "error"
}

export interface FlowEdge {
	id: string
	source: string
	target: string
	branch?: string
	type?: string
	sourceHandle?: string
	markerEnd?: string
	data?: { branch?: string }
}

type AlertHeader = Pick<AlertContext, "alert_id" | "alert_name" | "source" | "customer_code" | "status" | "severity" | "opened_at" | "created" | "dropped_iocs">

// Descriptive placeholders only — never a realistic fake value (per the builder's design rules).
export const ENTITY_TYPES = [
	{ key: "ip", label: "IP", icon: "carbon:network-3", placeholder: "IP address" },
	{ key: "host", label: "Host", icon: "carbon:bare-metal-server", placeholder: "hostname" },
	{ key: "user", label: "User", icon: "carbon:user", placeholder: "username" },
	{ key: "hash", label: "Hash", icon: "carbon:fingerprint-recognition", placeholder: "file hash" },
	{ key: "domain", label: "Domain", icon: "carbon:web-services-cluster", placeholder: "domain" },
	{ key: "url", label: "URL", icon: "carbon:link", placeholder: "URL" },
	{ key: "cve", label: "CVE", icon: "carbon:debug", placeholder: "CVE id" }
]
// RB-30: the only entity names the run inputs hold, show and send. `name in entities` would also be true for the plain
// object's inherited names (constructor, toString…), so a stored run naming one could add a value no input shows.
const ENTITY_KEYS: ReadonlySet<string> = new Set(ENTITY_TYPES.map(e => e.key))

export function createBuilder({ bodyRef }: { bodyRef: Ref<HTMLElement | null> }) {
	const message = useMessage()
	const dialog = useDialog()
	const route = useRoute()
	const router = useRouter()
	const authStore = useAuthStore()
	// Editor | Apps: the Apps page is `?view=apps` on this route (appsRoute.ts reads and writes the query)
	const apps = useAppsRoute()
	const appsView = computed(() => apps.state.value.view === "apps")
	// D38: the approvals queue (`?view=approvals`) covers the editor like the Apps page: its keys never reach the canvas
	const approvalsView = computed(() => apps.state.value.view === "approvals")
	// The library is a page over the editor (the start page: pick a playbook, then build or run it), like Apps.
	const libraryOpen = ref(false)
	/** A page hides the editor (Apps, the library); the approvals queue is a panel beside it. */
	const pageCovered = computed(() => appsView.value || libraryOpen.value)
	// Whichever covers it (a page, or the approvals panel), the editor's keys never reach the canvas meanwhile.
	const editorCovered = computed(() => pageCovered.value || approvalsView.value)
	const postingSummary = ref(false)
	// Whether the current run is a dry run (nothing executed, so there is no summary to post).
	const runDry = ref(false)
	// The current run's own alert and customer (from its status) — where its summary would be posted, which
	// can differ from the builder's alert after reopening a past run.
	const runAlertId = ref<number | null>(null)
	const runCustomer = ref<string | null>(null)

	const running = ref(false)
	// The current run's whole status (status, counts, who launched it, times), for the End block's outcome
	// and the End-panel; null before a run and while one starts.
	const runStatus = ref<PlaybookRunStatusResponse | null>(null)
	// The latest polled per-node run status (with timing) — feeds the run-view timeline.
	const runNodes = ref<PlaybookNodeRun[]>([])
	// The alert this builder was launched from (?alert=ID) — the write-back nodes act on it.
	const launchedAlertId = ref<number | null>(null)
	// The Apps & Actions catalogue (node types, artifacts, CoPilot Actions, the library), loaded once per
	// session; the inspector's pickers and the library drawer read the same answers.
	const cat = useCatalog({ alertId: () => launchedAlertId.value })
	const simulateMode = computed(() => cat.simulate.value)
	const nodeTypes = computed<PlaybookNodeType[]>(() => cat.nodeTypes.value)
	const defByType = computed(() => Object.fromEntries(nodeTypes.value.map(t => [t.type, t])) as Record<string, PlaybookNodeType>)
	// RB-30: a /node-types answer is held (a failed re-read keeps the last good one). Without one, defByType is empty and
	// every block would read as a type this CoPilot no longer offers, so no playbook, template or run is opened until it is.
	const nodeTypesHeld = computed(() => !!cat.sources.value.nodeTypes.data)
	const nodes = ref<FlowNode[]>([])
	const edges = ref<FlowEdge[]>([])
	// D12: the canvas flow direction and whether the dashed data links are drawn. Both are a per-user
	// convenience kept in localStorage (never on the graph as truth), restored on load; a saved playbook also
	// carries the direction in its graph meta, read on load so its handles face the right way.
	const LAYOUT_STORAGE = "rb.layout.v1"
	function readLayoutPrefs(): { direction: LayoutDirection; dataLinks: boolean } {
		try {
			const raw = typeof localStorage !== "undefined" ? localStorage.getItem(LAYOUT_STORAGE) : null
			if (raw) {
				const p = JSON.parse(raw)
				return { direction: p?.direction === "LR" ? "LR" : "TB", dataLinks: p?.dataLinks !== false }
			}
		} catch {
			// a blocked or corrupt store falls back to the defaults
		}
		return { direction: "TB", dataLinks: true }
	}
	const layoutPrefs = readLayoutPrefs()
	const layoutDirection = ref<LayoutDirection>(layoutPrefs.direction)
	const dataLinksVisible = ref(layoutPrefs.dataLinks)
	// Set true for the one upcoming persist when the direction is changed by *loading* a playbook (its author's
	// meta.layout): that applies to the canvas but must not overwrite the viewer's own stored TB/LR preference,
	// which stays authoritative for an unsaved canvas. The flag is consumed by the first watcher run and reset.
	let skipLayoutPersist = false
	watch([layoutDirection, dataLinksVisible], () => {
		if (skipLayoutPersist) {
			skipLayoutPersist = false
			return
		}
		try {
			if (typeof localStorage !== "undefined") {
				localStorage.setItem(LAYOUT_STORAGE, JSON.stringify({ direction: layoutDirection.value, dataLinks: dataLinksVisible.value }))
			}
		} catch {
			// best-effort: a blocked store just doesn't remember the choice
		}
	})
	// The block being pulsed by "Go to block", and the canvas's live zoom (for the toolbar readout and the
	// cards' overview mode), tracked from the Vue Flow viewport once the pane is ready. `animating` is on for a
	// moment during an auto-arrange so the nodes transition to their new positions.
	const pulseId = ref<string | null>(null)
	const canvasZoom = ref(0.9)
	const animating = ref(false)
	// D10: the Start / End anchors' positions (above the top-most block, below the bottom-most). Recomputed only
	// on a structural change, never during a drag, so the terminals stay put while a block is moved.
	const terminalLayout = ref(placeTerminals([]))
	// DE-2: the overlap resolver's state (the pass itself sits after the D19 history block, which it reads).
	// `boxMemo` is the largest painted size seen per card (terminals included), `fullMeasured` the cards measured
	// at a zoom that shows their real size; `loadPass` arms one check after a load ("saved" may move a saved
	// playbook's cards and say so, "view" is never an edit); a burst of passes is capped (MAX_RESOLVE_PASSES).
	const boxMemo = new Map<string, Box>()
	const fullMeasured = new Set<string>()
	let loadPass: "saved" | "view" | null = null
	let resolveFrame: number | null = null
	let resolveWanted = false
	let passesInBurst = 0
	let burstTimer: ReturnType<typeof setTimeout> | null = null
	// A pass the burst cap refused is asked for again when the burst ends, so the last growth is never left painted.
	let capRefused = false
	let lastFit: { x: number; y: number; zoom: number } | null = null
	// Vue Flow keeps a reused node id's GraphNode (and its `dimensions`) across a nodes write, and a reused
	// wrapper's ResizeObserver reports again only when its size changes: after a reset, those sizes are another
	// canvas's. So the memo reads Vue Flow's sizes only for ids that reported one since the reset
	// (`seenSinceReset`), and until the settle measurement (`settleMeasurements`: a forced re-measure of every card,
	// at full size even in overview) a reported size replaces the memo's instead of growing it.
	const seenSinceReset = new Set<string>()
	let measureGen = 0
	let settling = false
	// True only inside the settle measurement made in overview: the cards lay out at full size for that one
	// synchronous measure (never painted: it is set and cleared inside one frame's microtasks).
	const measuringFull = ref(false)
	/** The zoom the cards lay out for (PlaybookNode's overview switch): the canvas's, or 1 while measuring full size. */
	const cardZoom = computed(() => (measuringFull.value ? 1 : canvasZoom.value))
	function relayoutTerminals() {
		const m = refreshMemo()
		terminalLayout.value = m.size
			? placeTerminals(nodes.value, CARD_BOX, layoutDirection.value, { sizeOf: id => m.get(id), start: terminalSize(START_ID), end: terminalSize(END_ID) })
			: placeTerminals(nodes.value, CARD_BOX, layoutDirection.value)
	}
	watch(() => nodes.value.length, relayoutTerminals)
	watch(layoutDirection, relayoutTerminals)
	const selectedId = ref<string | null>(null)
	const customerCode = ref("")
	const customerLocked = ref(false)
	const entities = reactive<Record<string, string>>(Object.fromEntries(ENTITY_TYPES.map(e => [e.key, ""])))
	const candidates = reactive<Record<string, { value: string; source: string }[]>>({})
	const alertSummary = ref<AlertHeader | null>(null)
	// PB-8: the alert's collector assets (the server that received its log), named in the Run inputs panel.
	const alertCollectors = ref<string[]>([])
	// RB-3: an alert becomes the builder's alert only once its context answers. `alertSeq` drops an older load's
	// answer (and one that lands after Clear alert); `alertLoading` holds Run / Dry run while a load is in flight.
	let alertSeq = 0
	const alertLoading = ref(false)
	// the alert being loaded (named by the Debugger's loading note); null when none is
	const alertLoadingId = ref<number | null>(null)
	// The catalogue filters the loaded alert's host OS set (null: it set none). A switch or Clear alert puts each filter
	// back to all platforms while it still holds that value, so a filter the analyst picked since is kept.
	let alertOsFilters: { artifact: string | null; tech: string | null } = { artifact: null, tech: null }

	// --- D18: playbook identity (editable name, source, scope) and the unsaved-change flag ------------
	// Who the loaded graph is: its library id (null for New / a reopened run), where it came from, and the
	// editable metadata (name, description, tags, customer scope) a Save sends. `loadedName` stays a read-only
	// alias of the editable name so every existing binding keeps working.
	const loadedId = ref<string | null>(null)
	const loadedKind = ref<PlaybookSource>("new")
	const pbName = ref("")
	const pbDescription = ref("")
	const pbTags = ref<string[]>([])
	const pbScope = ref<string | null>(null)
	// D36: the scope the loaded playbook is STORED with (null = shared, or nothing saved is loaded). Not part of the
	// dirty snapshot: it only says whether Save may update in place (R20 refuses a non-admin's write to a shared row).
	const pbStoredScope = ref<string | null>(null)
	// D36: the Save-as modal's own scope pick (null = none picked; "" never reaches the server: `|| null`). Opened
	// from initialSaveScope: the customer in context, never Shared for a non-admin.
	const saveAsScope = ref<string | null>(null)
	const pbCreatedBy = ref<string | null>(null)
	const pbUpdatedAt = ref<string | null>(null)
	// D36: the server's used_by for the loaded saved playbook (R20: every parent, disabled or in customers the caller
	// can't see included), from the last load or save answer; null when nothing saved is loaded or it wasn't sent.
	const pbUsedBy = ref<number | null>(null)
	const loadedName = computed<string | null>(() => pbName.value || null)
	const sourceLabelText = computed(() => sourceLabel(loadedKind.value))
	const isSavedPlaybook = computed(() => isSavedNonTemplate(loadedKind.value, loadedId.value))
	// D36: Shared is offered (and a shared playbook changed) only by an admin; the server still decides (R20).
	const isAdmin = computed(() => authStore.isAdmin)
	const { globalCustomerCodes } = useGlobalCustomerFilter()
	// SH2: the customer whose Shuffle the Apps & Actions catalogue lists: the one the next launch sends (Run inputs,
	// which the alert fills) first, else the open run's, the alert's or the global filter's single customer with a note
	// that a launch needs it as the run's customer. The typed field is debounced: Shuffle isn't asked per keystroke.
	const shuffleLaunchCustomer = refDebounced(customerCode, SHUFFLE_CUSTOMER_DEBOUNCE_MS)
	const shuffleScope = computed(() =>
		resolveShuffleScope({
			launch: shuffleLaunchCustomer.value,
			run: runCustomer.value,
			alert: alertSummary.value?.customer_code ?? null,
			global: globalCustomerCodes.value || []
		})
	)
	cat.setShuffleCustomer(
		() => shuffleScope.value.code,
		() => shuffleScope.value.note
	)
	const customerOpts = useCustomerOptions()
	// Save updates in place only when the PUT can succeed: an admin, or this analyst's own customer-scoped playbook.
	// Otherwise Save reads "Save as copy" (a non-admin on a shared or another analyst's playbook).
	const canUpdateInPlace = computed(() =>
		canUpdateInPlaceOf({
			isSaved: isSavedPlaybook.value,
			isAdmin: isAdmin.value,
			user: authStore.userName,
			createdBy: pbCreatedBy.value,
			storedScope: pbStoredScope.value
		})
	)
	// The scope selects' options (Save-as modal, Settings): Shared first for an admin only, then the caller's
	// customers, then any code in play the list lacks. The scope a select shows is the scope that is sent.
	const customerList = computed(() =>
		customerOpts.options.value.map(o => {
			const value = typeof o.value === "string" ? o.value : String(o.value ?? "")
			return { label: typeof o.label === "string" ? o.label : value, value }
		})
	)
	const scopeOptions = computed(() =>
		scopeOptionsOf({
			isAdmin: isAdmin.value,
			customers: customerList.value,
			extraCodes: [pbScope.value, saveAsScope.value, customerCode.value]
		}).map(o => ({ label: o.label, value: o.value }))
	)
	// RB-23: the run's customer (Configure Start), never Shared: the caller's customers plus the code in play. List
	// only, like the Settings and Save-as pickers: a launch refuses a customer the caller isn't assigned
	// (resolve_launch_customer's 403), and a code no customer has would read nothing.
	const runCustomerOptions = computed(() =>
		scopeOptionsOf({ isAdmin: false, customers: customerList.value, extraCodes: [customerCode.value] }).map(o => ({
			label: o.label,
			value: o.value
		}))
	)
	// D36: the scope a Save would use for this canvas right now (the Save-as modal opens on it): pbScope once chosen,
	// else the customer in context. Settings shows it for an unsaved canvas, so the drawer and the modal agree.
	const defaultSaveScope = computed(() =>
		initialSaveScope({
			current: pbScope.value,
			isAdmin: isAdmin.value,
			loadedSaved: isSavedPlaybook.value,
			context: customerCode.value || alertSummary.value?.customer_code || null,
			globalCodes: globalCustomerCodes.value || []
		})
	)
	/** D36: whether the caller may delete a saved playbook (its creator or an admin); the server still decides. */
	function canDeletePlaybook(p: Pick<PlaybookSummary, "created_by">): boolean {
		return canDeletePlaybookOf({ isAdmin: isAdmin.value, user: authStore.userName, createdBy: p.created_by ?? null })
	}
	// RB-23: whether the customer list was asked for and answered (useCustomerOptions swallows a failure, so an
	// answered list that is empty means no customer is assigned to the caller, or the list couldn't be read)
	const scopeCustomersLoaded = ref(false)
	const scopeCustomersLoading = computed(() => customerOpts.loading.value)
	/** Fetch the caller's customers for the scope selects (cached once per session, reset at logout). */
	function loadScopeCustomers() {
		return Promise.resolve(customerOpts.load()).finally(() => {
			scopeCustomersLoaded.value = true
		})
	}
	/** RB-23: ask for the caller's customers again (Retry when the list came back empty). */
	function reloadScopeCustomers() {
		return Promise.resolve(customerOpts.reload()).finally(() => {
			scopeCustomersLoaded.value = true
		})
	}
	// The gear drawer and the Save-as modal.
	const settingsOpen = ref(false)
	const saveAsOpen = ref(false)
	// The dirty flag is a pure compare of two snapshots: the graph (positions, bindings, edges, for-each, names,
	// notes and the flow direction; Start/End stripped) AND the playbook identity (name, description, tags,
	// scope), so renaming the playbook or editing its Settings metadata marks it dirty and arms the leave guards
	// too. It is null until the first markClean, so a never-loaded canvas is never dirty; it clears exactly on
	// load and on save.
	const baseline = ref<string | null>(null)
	function currentSnapshot(): string {
		return builderSnapshot(nodes.value, edges.value, layoutDirection.value, {
			name: pbName.value,
			description: pbDescription.value,
			tags: pbTags.value,
			// "" (an admin's explicit Shared) and null both save as Shared: the same playbook, never a change.
			scope: pbScope.value || null
		})
	}
	// RB-38: the playbook identity as it stands (scope raw: an admin's explicit "" stays ""; the snapshot folds it).
	interface SaveIdentity {
		name: string
		description: string
		tags: string[]
		scope: string | null
	}
	function identityOf(): SaveIdentity {
		return { name: pbName.value, description: pbDescription.value, tags: [...pbTags.value], scope: pbScope.value }
	}
	// RB-15: the blocks the last load could not rebuild (a type this CoPilot no longer offers), and the kept blocks whose
	// inputs were cleared because they read one. While any are listed a Save over the stored playbook asks first (it would
	// remove them from it). They are not unsaved changes: leaving or replacing the canvas loses nothing, since the stored
	// playbook still has them, so they never trip the leave / replace guards. Every other markClean (a save, a clear, a
	// run reopened, another load) clears them, and with them the load's warning.
	const droppedOnLoad = shallowRef<DroppedBlock[]>([])
	const detachedOnLoad = shallowRef<DetachedBlock[]>([])
	// The load's warning stays until the analyst closes it or the list is cleared (a long list needs the time to read).
	let droppedToast: MessageReactive | null = null
	function closeDroppedToast() {
		droppedToast?.destroy()
		droppedToast = null
	}
	// Capture the loaded/saved graph as the clean baseline. Called in a nextTick on every load path so Vue
	// Flow's first position write-back is already folded in (and positions are rounded, the second guard).
	function markClean(dropped: DroppedBlock[] = [], detached: DetachedBlock[] = []) {
		baseline.value = currentSnapshot()
		droppedOnLoad.value = Array.isArray(dropped) ? dropped : []
		detachedOnLoad.value = droppedOnLoad.value.length && Array.isArray(detached) ? detached : []
		if (!droppedOnLoad.value.length) closeDroppedToast()
	}
	onBeforeUnmount(closeDroppedToast)
	// RB-30: every canvas load (a playbook, a template, a run) takes a number; an older one that answers after a newer
	// one started never lands over it. And the one "couldn't open" refusal shown while the block library hasn't loaded.
	let canvasLoadSeq = 0
	// RB-38: which canvas is on screen. Bumped only when another canvas lands (resetHistory: a Clear, a playbook or
	// template applied, a run opened, Edit as new), never by a load that is refused or still waiting, so a save's answer
	// lands only on the canvas its request was built from.
	let canvasGen = 0
	// RB-38: the baseline of a canvas detached from a deleted playbook; it never equals a snapshot (those start with "{"),
	// so the canvas reads unsaved while it has blocks (an emptied one has nothing to keep), until a save, a load or a Clear.
	const DETACHED_BASELINE = "rb-38:detached"
	// RB-38: the canvas (canvasGen) detached from a deleted playbook, so Save as offers its own name, not "<name> copy";
	// and the ids deleted from this builder, so a PUT answering after its playbook's delete never says just "Saved".
	let detachedGen: number | null = null
	const deletedIds = new Set<string>()
	let unloadedDialog: DialogReactive | null = null
	function closeUnloadedDialog() {
		unloadedDialog?.destroy()
		unloadedDialog = null
	}
	// RB-30: once the builder is gone (a logout, leaving the page) a load still waiting on the block library says nothing
	let builderUnmounted = false
	onBeforeUnmount(() => {
		builderUnmounted = true
		closeUnloadedDialog()
	})
	// RB-30: how many loads are waiting on the block library right now; the canvas says so while any is
	const blockLibraryWaits = ref(0)
	const blockLibraryLoading = computed(() => blockLibraryWaits.value > 0)
	const isDirty = computed(() => {
		if (baseline.value === null) return false
		// RB-38: a canvas detached from a deleted playbook is unsaved only while it holds blocks
		if (baseline.value === DETACHED_BASELINE) return nodes.value.length > 0
		return currentSnapshot() !== baseline.value
	})
	// --- D18 + D22: what to fix before launch, in ONE list -----------------------------------------
	// D18's client checks (missing required inputs, unbranched Decisions) merged with the server's last answer
	// (POST /validate, or a refused / warned Save or Launch). A server issue rings its block and lists in the
	// panel only while that block is structurally unchanged since the answer (validationIssues.ts).
	const serverIssues = ref<ServerIssueRecord | null>(null)
	// The warnings a refused Save / Launch would otherwise erase (a refusal lists errors only), each judged on
	// the canvas of the answer that reported it; replaced by the next Validate or successful Save.
	const carriedWarnings = ref<ServerIssueRecord | null>(null)
	const validating = ref(false)
	// SB-27D: the Validate requests still waiting for an answer (a forced one can overlap the analyst's own)
	let validatesInFlight = 0
	const issuesOpen = ref(false)
	// Bumped by every validate/save/launch and by a load/clear: an answer whose token is stale is dropped.
	let issueSeq = 0
	// A refused Save as keeps the name the analyst typed for the next open of the modal.
	let keepSaveName = false
	const hasServerRecord = computed(() => !!serverIssues.value || !!carriedWarnings.value)
	// Lazy: nothing is fingerprinted while there is no server record.
	// CF-D1: the basis carries the customer and alert too: a Shuffle issue (or a clean check of Shuffle blocks) holds
	// only for the context it was judged in.
	function currentBasis() {
		return issueBasis(nodes.value, edges.value, contextKey(customerCode.value || null, launchedAlertId.value))
	}
	const issueBasisNow = computed(() => (hasServerRecord.value ? currentBasis() : null))
	const liveServer = computed(() =>
		hasServerRecord.value ? liveServerIssues([serverIssues.value, carriedWarnings.value], issueBasisNow.value) : []
	)
	// CF-8: the default's limit is the catalogue's binding_default_max, so the issues list and the field agree
	const clientIssues = computed(() => playbookIssues(nodes.value, edges.value, cat.bindingDefaultMax.value))
	const issues = computed(() => mergeIssues(clientIssues.value, liveServer.value, nodes.value))
	const issueCount = computed(() => issues.value.length)
	// The rings: after a server answer every listed block is ringed (its client rows too, so a card's badge
	// counts what the panel lists for it); before any answer the client checks keep their own card cues.
	// Memoized, so a drag (which re-runs the basis) never hands every card a new prop.
	const issueMarks = computed<Map<string, NodeIssueMark>>(prev => {
		const next = nodeIssueMarks(liveServer.value, nodes.value, hasServerRecord.value ? clientIssues.value : [])
		return prev && sameMarks(prev, next) ? prev : next
	})
	// "clean" / "partial" (clean, but a sub-playbook is only checked at launch) / null: what the last check vouches for.
	const issueCheckState = computed(() => (issueCount.value === 0 ? checkState(serverIssues.value, issueBasisNow.value, nodes.value) : null))
	const issueCheckedClean = computed(() => issueCheckState.value === "clean")
	const issueCheckPartial = computed(() => issueCheckState.value === "partial")
	// RB-31: the last Validate checked this graph's Shuffle blocks for another customer or alert than a launch sends (a
	// use-case template validated for its section's customer while the Run inputs name none): the sentence that says so,
	// else null. Nothing reads clean then; the launch asks to validate for its own context first.
	const issueCheckedElsewhere = computed<string | null>(() => {
		if (!hasServerRecord.value) return null
		const c = checkedElsewhere(serverIssues.value, issueBasisNow.value, nodes.value)
		return c ? checkedElsewhereText(c, launchTargetText()) : null
	})
	function clearServerIssues() {
		issueSeq++
		serverIssues.value = null
		carriedWarnings.value = null
		issuesOpen.value = false
		keepSaveName = false
	}
	// A refusal keeps the previous answer's warnings beside its errors; any other answer replaces them.
	function recordServer(seq: number, rec: ServerIssueRecord, refusal = false): boolean {
		if (seq !== issueSeq) return false
		carriedWarnings.value = refusal ? carryWarnings(serverIssues.value, carriedWarnings.value) : null
		serverIssues.value = rec
		return true
	}
	// Opened a tick later, so the chip (v-if on the count) is mounted before its popover shows.
	function openIssues() {
		showPlaybookTab()
		nextTick(() => {
			issuesOpen.value = true
		})
	}
	// CF-D1: the name a reopened run was launched under (its status's playbook_name), sent with a launch from that
	// canvas so the new run isn't "Unsaved playbook". Launch-only: Save never reads it. Cleared by every identity reset.
	let reopenedName: string | null = null
	function resetIdentity(kind: PlaybookSource) {
		clearServerIssues()
		reopenedName = null
		loadedId.value = null
		loadedKind.value = kind
		pbName.value = ""
		pbDescription.value = ""
		pbTags.value = []
		pbScope.value = null
		pbStoredScope.value = null
		pbCreatedBy.value = null
		pbUpdatedAt.value = null
		pbUsedBy.value = null
	}
	function adoptPlaybook(pb: PlaybookSummary) {
		reopenedName = null
		loadedId.value = pb.id
		loadedKind.value = pb.is_template ? "template" : "saved"
		pbName.value = pb.name
		pbDescription.value = pb.description || ""
		pbTags.value = [...(pb.tags || [])]
		pbScope.value = pb.customer_code ?? null
		pbStoredScope.value = pb.is_template ? null : (pb.customer_code ?? null)
		pbCreatedBy.value = pb.created_by ?? null
		pbUpdatedAt.value = pb.updated_at ?? null
		pbUsedBy.value = !pb.is_template && typeof pb.used_by === "number" ? pb.used_by : null
	}
	// Unsaved-change guards (only while dirty, so a clean editor is never blocked). onBeforeRouteLeave binds to
	// the routed component because createBuilder() runs synchronously in ResponseBuilder.vue's setup.
	onBeforeRouteLeave((_to, _from, next) => {
		if (!isDirty.value) return next()
		// PB-11: every way the dialog closes answers the navigation, exactly once. Esc, the X and a mask click are
		// Stay; without an answer the navigation stayed pending (after Back the URL already showed the previous page).
		let settled = false
		const answer = (leave: boolean) => {
			if (settled) return
			settled = true
			if (leave) next()
			else next(false)
		}
		dialog.warning({
			title: "Leave the builder?",
			content: "You have unsaved changes to this playbook. Leave without saving?",
			positiveText: "Leave",
			negativeText: "Stay",
			onPositiveClick: () => answer(true),
			onNegativeClick: () => answer(false),
			onClose: () => answer(false),
			onMaskClick: () => answer(false),
			onEsc: () => answer(false),
			onAfterLeave: () => answer(false)
		})
	})
	function onBeforeUnload(e: BeforeUnloadEvent) {
		if (!isDirty.value) return
		e.preventDefault()
		e.returnValue = ""
	}
	onMounted(() => window.addEventListener("beforeunload", onBeforeUnload))
	onBeforeUnmount(() => window.removeEventListener("beforeunload", onBeforeUnload))

	// Phase 2: the Velociraptor collect catalogue (the catalogue's artifacts answer).
	const catalog = computed<CatalogArtifact[]>(() => cat.artifacts.value)
	const catalogLoading = computed(() => cat.isLoading("artifacts"))
	const catalogOsFilter = ref<string | null>(null)
	const artifactOsOptions = [
		{ label: "All systems", value: null },
		{ label: "Windows", value: "Windows" },
		{ label: "Linux", value: "Linux" },
		{ label: "macOS", value: "MacOS" },
		{ label: "Generic", value: "Generic" }
	]

	// The CoPilot Actions catalogue (remediation/response scripts): the catalogue's actions answer.
	const actionCatalog = computed<CopilotActionItem[]>(() => cat.actions.value)
	const actionCatalogLoading = computed(() => cat.isLoading("actions"))
	// Why the action picker is empty: the inventory's own reason, or the request's error.
	const actionsUnavailableText = computed(() => {
		const src = cat.sources.value.actions
		return src.data?.status_reason || src.error || "No CoPilot Actions available — check the deployment's COPILOT_API_KEY."
	})
	const actionTechFilter = ref<string | null>(null)
	const actionTechOptions = [
		{ label: "All technologies", value: null },
		{ label: "Windows", value: "Windows" },
		{ label: "Linux", value: "Linux" },
		{ label: "macOS", value: "macOS" },
		{ label: "Wazuh", value: "Wazuh" },
		{ label: "Velociraptor", value: "Velociraptor" },
		{ label: "Network", value: "Network" },
		{ label: "Cloud", value: "Cloud" }
	]

	const selectedNode = computed(() => nodes.value.find(n => n.id === selectedId.value) || null)
	// "Adding after <block>" for a picker row (D11): the anchor a chosen Action/Playbook chains after, with the
	// Decision branch, a drag position, or an edge to splice carried through from the "+"/drag that opened Add.
	const addAfterCtx = ref<{ source: string; branch?: string; position?: { x: number; y: number }; spliceEdge?: string } | null>(null)
	// D11: the floating block menu (opened by a "+" or a connect-drag onto empty canvas); null when closed. Where
	// the chosen block lands is carried on it: below `source`, at a drag `position`, or spliced onto `spliceEdge`.
	const blockMenu = ref<{ x: number; y: number; source: string; branch?: string; position?: { x: number; y: number }; spliceEdge?: string } | null>(null)
	// "Adding after <block>": a new block from Apps & Actions is chained after the picker anchor (a "+"/handle
	// row that opened Add), else after the selected block.
	const addAfterLabel = computed(() => {
		const anchor = addAfterCtx.value?.source
		if (anchor) return isTerminalId(anchor) ? "Start" : blockRef(anchor)
		return selectedNode.value ? blockRef(selectedNode.value.id) : null
	})
	// Block names by id (D09), for the cards' bindings, the for-each and branch pickers and the timeline — a
	// block's name falls back to its type label. The same object comes back while the names are unchanged, so
	// dragging or polling doesn't hand every card a new prop.
	const nodeLabels = computed<Record<string, string>>(prev => {
		const next = Object.fromEntries(nodes.value.map(n => [n.id, n.data.name || n.data.def.label]))
		return prev && sameRecord(prev, next) ? prev : next
	})
	const typeLabels = computed(() => Object.fromEntries(nodeTypes.value.map(t => [t.type, t.label])))

	// --- D24: a sub-playbook's inner run state, gathered onto its block -------------------------------------
	// The backend inlines a sub-playbook at launch (`<block>/<inner id>`) and sends no row for the block itself, so its
	// card is a rollup of the inner rows (subplaybookRuns.ts) and its inspector lists them with their own cards.
	/** The inner row an inspector should open on (a Debugger or timeline click on an inner block); null otherwise. */
	const innerFocusId = ref<string | null>(null)
	const subBlocks = computed(() => nodes.value.map(n => ({ id: n.id, type: n.data.def.type })))
	/** A node type's risk (`change` marks an approval-gated block, for the deferred-skip rule). */
	function riskOfType(type: string): string | null {
		return own(defByType.value, type)?.risk ?? null
	}
	/** The run is not over yet (running, or waiting on an approval): a skip its resume is about to run is still pending. */
	function runIsOpen(status: string | null | undefined): boolean {
		return status === "running" || status === "awaiting_approval"
	}
	/** Every inner run gathered under its sub-playbook block (only for blocks on the canvas). */
	const innerByBlock = computed(() =>
		gatherInnerRuns(subBlocks.value, runNodes.value, {
			graph: runStatus.value?.graph ?? null,
			runOpen: runIsOpen(runStatus.value?.status),
			riskOf: riskOfType
		})
	)
	/** Block names by id, inner run blocks' own names included (an untrusted source inside a sub-playbook is named). */
	const runLabels = computed<Record<string, string>>(() => ({
		...Object.fromEntries(
			runNodes.value.filter(r => outerBlockId(r.node_id) && typeof r.name === "string" && r.name.trim()).map(r => [r.node_id, String(r.name)])
		),
		...nodeLabels.value
	}))
	/** A sub-playbook block's inner rows, for its inspector: the rows with a decision card first. */
	function subplaybookInner(blockId: string): InnerRow[] {
		return innerRows(innerByBlock.value.get(blockId) ?? [], {
			typeLabels: typeLabels.value,
			riskOf: riskOfType,
			names: runLabels.value,
			outerNames: outerNamesOf(`${blockId}/`, nodeLabels.value),
			hasCheckNote: nodeId => shuffleCheckNote(nodeId) !== null
		})
	}
	// The canvas instance (from @pane-ready) and a one-shot "fit once the replaced nodes are measured".
	let flow: VueFlowStore | null = null
	let pendingFit = false
	// PB-4: the pending fit's generation (a later load's deadline replaces an earlier one's) and whether it keeps a
	// readable zoom (a load's fit does; the toolbar's Fit shows every block).
	let fitGen = 0
	let fitReadable = true
	// Whether the fit that left the view at `lastFit` kept the readable floor: a layout-correction refit of that view
	// repeats the same kind of fit (a toolbar Fit stays a Fit of every block).
	let lastFitReadable = true
	function onPaneReady(instance: VueFlowStore) {
		flow = instance
		// Track the live zoom so the toolbar's % readout and the cards' overview mode follow pan/zoom.
		watch(() => instance.viewport.value.zoom, z => (canvasZoom.value = z), { immediate: true })
		// DE-2: a resolver pass that waited for a drag runs once the drag ends.
		instance.onNodeDragStop?.(() => {
			if (resolveWanted) {
				resolveWanted = false
				requestResolve()
			}
		})
	}
	// The measured size of each on-canvas card (the largest Vue Flow's `dimensions` reported, DE-2's memo), so an
	// auto-arrange separates real cards by their real (full-zoom) sizes, not the nominal box.
	function measuredSizes(): Map<string, { w: number; h: number }> {
		const memo = refreshMemo()
		const out = new Map<string, { w: number; h: number }>()
		for (const n of nodes.value) {
			const box = memo.get(n.id)
			if (box) out.set(n.id, { w: box.w, h: box.h })
		}
		return out
	}
	/** PB-4: whether every block has a measured size and no settle measurement is under way (the resolver's own rule). */
	function canvasMeasured(): boolean {
		refreshMemo()
		return !settling && nodes.value.every(n => boxMemo.has(n.id))
	}
	/**
	 * The pending fit, once every block is measured (PB-4: a fit before Vue Flow had the cards' sizes fitted nothing on
	 * a slow load). `force` fits now anyway (the deadline, or the toolbar's Fit). Fits into the visible canvas.
	 */
	function fitNow(force = false) {
		if (!pendingFit) return
		if (!force && !canvasMeasured()) return
		pendingFit = false
		const readable = fitReadable
		fitReadable = true
		Promise.resolve(fitVisible(readable)).then(() => {
			const v = flow?.viewport?.value
			lastFit = v ? { x: v.x, y: v.y, zoom: v.zoom } : null
			lastFitReadable = readable
		})
	}
	/**
	 * Fit after a load: the resolver pass fits once every card is measured (runResolvePass); should that never come,
	 * the deadline fits anyway. A later load's fit replaces an earlier one's deadline (the generation).
	 */
	function scheduleFit() {
		pendingFit = true
		fitReadable = true
		const gen = ++fitGen
		setTimeout(() => {
			if (gen === fitGen && pendingFit) fitNow(true)
		}, FIT_DEADLINE_MS)
		requestResolve()
	}
	// The first measurement of replaced nodes: the resolver pass checks them for overlaps and fits once after.
	function onNodesInitialized() {
		requestResolve()
	}
	function occupiedSpots(): { x: number; y: number }[] {
		return nodes.value.map(n => n.position)
	}

	// --- the three-pane workspace: the Build and Data panes' widths, rails, overlays and maximize (D07) ----
	const { width: bodyWidth } = useElementSize(bodyRef)
	const { width: viewportWidth } = useWindowSize()
	const ws = useWorkspace({
		user: () => authStore.userName,
		bodyWidth,
		viewportWidth,
		hasRun: () => runNodes.value.length > 0
	})
	// RB-41: a sheet or the maximized Data pane hides the canvas (it is inert behind it): no key may then change it unseen
	const canvasCovered = computed(() => floatCover(ws.leftState.value, ws.rightState.value).canvas)
	// --- the two modes: Build edits the graph (the catalogue on the left, the selected block's settings or the
	// playbook's on the right); Run launches it and reads the run (inputs, launch and timeline on the left, the
	// selected block's result and the run log on the right). The canvas stays; only the two panes change. Every
	// run command lives in Run and every editing command in Build, so none is offered twice.
	const mode = ref<BuilderMode>("build")
	/** The right pane's tab in Build: the selected block's settings, or the playbook's own (settings, issues). */
	const inspectorTab = ref<InspectorTab>("block")
	// The mode a loaded playbook opens in: Build (the library's Edit, a row click) or Run (its Run button).
	let loadMode: BuilderMode = "build"
	/** In Run the graph is read, never edited: no drag, connect, add, paste or delete. */
	const canvasReadOnly = computed(() => mode.value === "run")
	function setMode(m: BuilderMode) {
		mode.value = m
	}
	/**
	 * Whether the Run pane shows the run inputs in full (the alert, the customer, every entity) or one summary line.
	 * Null follows the context: in full while there is nothing to summarize (no alert, no run), else the line.
	 */
	const runInputsOpen = ref<boolean | null>(null)
	/** Run, expanded: the run's blocks as a list of steps over the canvas and the right pane (RunExpanded.vue). */
	const runExpanded = ref(false)
	watch(mode, m => {
		if (m !== "run") runExpanded.value = false
	})
	/** The playbook's own tab (name, scope, issues, save as copy): Build, the right pane. */
	function showPlaybookTab() {
		leaveApps()
		mode.value = "build"
		inspectorTab.value = "playbook"
		ws.reveal("right")
	}
	/**
	 * PB-4: fit the blocks into the part of the canvas an open overlay pane leaves visible, keeping a readable zoom when
	 * `readable` (a graph too large is then shown from its start). Vue Flow's own fitView when the store can't say where
	 * the blocks are (no viewport setter, no canvas size, nothing measured).
	 */
	function fitVisible(readable: boolean): Promise<unknown> {
		const store = flow
		if (!store) return Promise.resolve()
		const canvasWidth = store.dimensions?.value?.width ?? 0
		const canvasHeight = store.dimensions?.value?.height ?? 0
		if (typeof store.setViewport !== "function" || !(canvasWidth > 0)) return Promise.resolve(store.fitView?.({ padding: FIT_PADDING }))
		const rects = (store.nodes?.value ?? []).map(n => {
			const p = n.computedPosition ?? n.position
			const terminal = n.id === START_ID ? ("start" as const) : n.id === END_ID ? ("end" as const) : undefined
			return { x: p.x, y: p.y, w: n.dimensions?.width ?? 0, h: n.dimensions?.height ?? 0, terminal }
		})
		const insets = visibleInsets({
			leftState: ws.leftState.value,
			rightState: ws.rightState.value,
			leftWidth: ws.left.effectiveWidth.value,
			rightWidth: ws.right.effectiveWidth.value,
			canvasWidth
		})
		const minZoom = store.minZoom?.value ?? 0.3
		const maxZoom = Math.min(FIT_MAX_ZOOM, store.maxZoom?.value ?? FIT_MAX_ZOOM)
		const vp = fitNodes({
			nodes: rects,
			width: canvasWidth,
			height: canvasHeight,
			insets,
			padding: FIT_PADDING,
			minZoom,
			maxZoom,
			readableZoom: readable ? READABLE_FIT_ZOOM : undefined,
			direction: layoutDirection.value
		})
		if (!vp) return Promise.resolve(store.fitView?.({ padding: FIT_PADDING }))
		return Promise.resolve(store.setViewport(vp))
	}

	// --- adding a block: "+", Enter, a double-click or a drop on the canvas (useBlockPlacement) ------
	const placement = useBlockPlacement({
		nodes,
		selectedId,
		defByType: () => defByType.value,
		byKey: () => cat.model.value.byKey,
		connect: (source, target) => onConnect({ source, target }),
		toFlow: p => (flow ? flow.screenToFlowCoordinate(p) : null),
		warn: text => message.warning(text),
		onAdded: def => {
			ensureNames()
			if (def.type === "velociraptor_collect") loadCatalog()
			if (def.type === "copilot_action") loadActions()
			if (def.type === "subplaybook") loadPlaybookOptions()
		},
		noteUsed: key => cat.noteUsed(key)
	})
	const { dropDepth, onCanvasDragEnter, onCanvasDragLeave, onCanvasDragOver, onCanvasDrop, endDrag } = placement
	onMounted(() => window.addEventListener("dragend", endDrag))
	onBeforeUnmount(() => window.removeEventListener("dragend", endDrag))

	// The banners under the top bar: the open run's "Simulated run" (D26, for as long as that run is on screen),
	// then simulation, a degraded Velociraptor and the CoPilot Actions state.
	// The change node types (backend risk="change"): the built-in set plus any the registry names, so the "no endpoint
	// was changed" claim is checked against every change action that ran (runState.simulationState).
	const changeTypes = computed<ReadonlySet<string>>(
		() => new Set([...CHANGE_NODE_TYPES, ...nodeTypes.value.filter(t => t.risk === "change").map(t => t.type)])
	)
	const banners = computed(() => [...runBanners(runStatus.value, changeTypes.value), ...topBanners(cat.simulate.value, cat.sources.value)])
	// The playbook's blast radius in words: its blocks, writes, approvals, a close of the alert/case, the write
	// ceiling of a for-each (the run's cap: a for-each list is only known at run time), and where indicators go.
	const chips = computed(() => blastChips(nodes.value))

	// How many nodes have finished (any non-pending/running state), shown while a run is in flight.
	// D24: counted over the run's own rows (a sub-playbook's inner blocks included, its synthetic exit joins left out).
	const runProgress = computed(() => (running.value ? runProgressOf(runNodes.value) : null))
	// The blocks in run order, for the Data pane's ◀ ▶ stepping (the run's own order first, then top to bottom).
	const runOrderIds = computed(() => {
		// D24: an inner run row stands for its sub-playbook block on the canvas.
		const onCanvas = new Set(nodes.value.map(n => n.id))
		return runOrder(
			nodes.value.map(n => n.id),
			Object.fromEntries(nodes.value.map(n => [n.id, n.position])),
			runNodes.value.map(n => canvasBlockFor(n.node_id, onCanvas) ?? n.node_id)
		)
	})

	// Delete / Backspace removes the selected node, only from the canvas (or nothing focused): never from
	// a field, nor from a button, switch or tab in the side panel, the result viewer or its full view.
	function onKeydown(e: KeyboardEvent) {
		// the editor is hidden under the Apps page or the approvals queue: its keys don't reach it
		if (editorCovered.value || canvasCovered.value || canvasReadOnly.value) return
		if (e.key !== "Delete" && e.key !== "Backspace") return
		const el = document.activeElement as HTMLElement | null
		if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)) return
		if (el && el !== document.body && !el.closest(".vue-flow")) return
		// D19: delete every selected block (a Shift-box / Ctrl-click multi-select, which may leave selectedId
		// null), as one reactive mutation so a single Ctrl+Z restores them all with their edges and bindings.
		// selectedNodeIds excludes Start and End and ignores a stale Vue Flow selection; nothing is a no-op.
		// PB-11: Vue Flow's own delete key is off, so this is the only delete path, for connections too (Backspace only,
		// deleteKeyTargets); the focus guards above keep a side-panel or modal button from deleting anything.
		const t = deleteKeyTargets(e.key, selectedNodeIds(), selectedEdgeIds())
		if (t.blocks.length) {
			e.preventDefault()
			removeNodes(t.blocks, t.edges)
		} else if (t.edges.length) {
			e.preventDefault()
			removeEdges(t.edges)
		}
	}
	// Esc: restore a maximized Data pane, close a pane floating over the canvas (DE-5b: from anywhere in the editor,
	// unless an open modal, menu or popconfirm owns Esc, or focus is in a select or the datapath picker; a plain text
	// field of the floating pane doesn't keep it; focus then goes back to what opened it), leave Configure for Add, or
	// clear the add anchor. Focus outside the builder (CoPilot's sidebar) does nothing.
	function onEscape(e: KeyboardEvent) {
		// the approvals panel beside the editor closes on Esc, unless a modal, menu or select of its own is open
		if (e.key === "Escape" && approvalsView.value && !e.defaultPrevented && !layerOwnsEscape(document)) {
			apps.showEditor()
			return
		}
		if (e.key !== "Escape" || editorCovered.value) return
		if (ignoresEscape(e, { fieldsCloseFloat: !!ws.overlayOpen.value && !ws.maximized.value })) return
		const active = document.activeElement as Element | null
		const owner = active?.closest?.(".rb-build-pane, .rb-run-pane, .rb-canvas, .rb-data") ?? null
		// the Run pane holds the selected block's decision cards, as Configure did: Esc there leaves the block too
		const zone = owner?.classList.contains("rb-build-pane") || owner?.classList.contains("rb-run-pane")
			? "build"
			: owner?.classList.contains("rb-canvas")
				? "canvas"
				: owner?.classList.contains("rb-data")
					? "data"
					: !active || active === document.body || active.closest?.(".rb")
						? "editor"
						: null
		const action = escapeAction({
			// a block's settings are the right pane's Block tab in Build: Esc there leaves the block, as it did in Configure
			zone: zone === "data" && mode.value === "build" ? "build" : zone,
			buildMode: selectedNode.value ? "configure" : "add",
			hasSelection: !!selectedId.value,
			overlayOpen: !!ws.overlayOpen.value,
			maximized: ws.maximized.value
		})
		if (!action) return
		if (action === "restore") ws.toggleMaximize()
		else if (action === "back-to-add" || action === "clear-anchor") selectedId.value = null
		else if (action === "close-overlay" && ws.overlayOpen.value && !layerOwnsEscape(document)) closeOverlayByEscape()
	}
	// Ctrl/Cmd+` opens the Data pane's Debugger tab (SOAR's debugger shortcut). Calls openDebugger (a hoisted
	// function) so this handler never names the later `dataTab`/`ws` refs directly.
	function onDebuggerShortcut(e: KeyboardEvent) {
		if (editorCovered.value) return
		if ((e.ctrlKey || e.metaKey) && e.key === "`") {
			e.preventDefault()
			openDebugger()
		}
	}
	onMounted(() => {
		window.addEventListener("keydown", onKeydown)
		window.addEventListener("keydown", onEscape)
		window.addEventListener("keydown", onDebuggerShortcut)
	})
	onBeforeUnmount(() => {
		window.removeEventListener("keydown", onKeydown)
		window.removeEventListener("keydown", onEscape)
		window.removeEventListener("keydown", onDebuggerShortcut)
	})

	const NODE_PREFIX = "__node__:"
	const ITEM_BINDING = "__item__"
	// D36: the blocks an input of `node` may read: never itself nor anything downstream of it (a cycle).
	function upstreamCandidates(node: FlowNode): FlowNode[] {
		const below = descendantsOf(node.id, nodes.value, edges.value)
		return nodes.value.filter(n => n.id !== node.id && !below.has(n.id))
	}
	function bindingOptions(node: FlowNode | null) {
		const others = (node ? upstreamCandidates(node) : []).map(n => ({
			label: `Output of ${blockRef(n.id)}`,
			value: `${NODE_PREFIX}${n.id}`
		}))
		return [
			...ENTITY_TYPES.map(e => ({ label: `Entity: ${e.label}`, value: e.key })),
			...(others.length ? [{ type: "group", label: "From a node", key: "__nodes__", children: others }] : []),
			// When this block runs "for each" item of a list, an input can read the current item (RB-2D: not when the
			// server refuses that loop, so it has no item to read).
			...(node?.data.foreach && foreachRefusal(node.data.def.type, node.data.def.risk, node.data.bindings) === null
				? [{ label: "Current item field", value: ITEM_BINDING }]
				: []),
			{ label: "Custom value", value: "__literal__" }
		]
	}

	function candidatesFor(type: string): { value: string; source: string }[] {
		return candidates[type] || []
	}

	/**
	 * Adds a catalogue entry's preset block (section 4.5) and records it in Recently used: after the selected
	 * block (`default`, "Add after") or as a new root ("Add to playbook"). Returns the new block's id.
	 */
	function addEntry(entry: CatalogEntry, where: AddWhere = "default"): string | null {
		// D11: a picker row (Action/Playbook) opened Add anchored to a "+"/drag/splice context — chain the
		// chosen entry there, whichever way the browser added it, then drop the anchor.
		const ctx = addAfterCtx.value
		if (ctx && where !== "root") {
			const id = placeForContext(ctx, entry)
			addAfterCtx.value = null
			return id
		}
		// Going to root consumes the anchor too (exactly as the chip's × does), so a later list-click isn't
		// silently chained onto the original anchor — and onto its Decision branch — that the analyst left.
		if (where === "root") {
			addAfterCtx.value = null
			return placement.addEntry(entry, { after: null })
		}
		if (where === "after") return placement.addEntry(entry, { after: selectedId.value })
		return placement.addEntry(entry)
	}

	/** Brings a block into view when it was placed outside the visible canvas. */
	function revealBlock(id: string) {
		const node = nodes.value.find(n => n.id === id)
		if (!flow || !node) return
		if (!outsideView(node.position, CARD_BOX, flow.viewport.value, flow.dimensions.value)) return
		const reduced = typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
		flow.setCenter(node.position.x + CARD_BOX.w / 2, node.position.y + CARD_BOX.h / 2, {
			zoom: flow.viewport.value.zoom,
			duration: reduced ? 0 : 200
		})
	}

	/** An add from the Apps page: back to the Editor, the new block placed, selected and in view. */
	function addFromApps(entry: CatalogEntry, where: AddWhere) {
		const id = addEntry(entry, where)
		if (!id) return
		apps.showEditor()
		revealBlock(id)
	}

	/**
	 * SB-17D: a datastore key picked on the Apps page's Shuffle datastore browser. The selected block is filled only when
	 * it is a datastore read still waiting for its key (no loop, the key blank, not listing its category, nothing bound:
	 * datastoreKeyUse), so nothing the analyst configured is replaced; otherwise a new read block is added with that key
	 * and category. Only the bindings change: nothing is read from Shuffle here, and Undo takes it back.
	 */
	function useDatastoreKey(key: string, category: string) {
		const sel = selectedNode.value
		let id: string | null = null
		if (sel && datastoreKeyUse(sel) === "fill") {
			Object.assign(sel.data.bindings, useKeyBindings(key, category))
			id = sel.id
			message.success(`${blockRef(sel.id)} now reads the key ${visibleText(key)}`)
		} else {
			const entry = cat.model.value.byKey.get(`node:${SHUFFLE_DATASTORE_TYPE.read}`)
			if (!entry) {
				message.warning("The datastore read block is not offered here")
				return
			}
			const preset = applyPreset(entry)
			id = addEntry({ ...entry, preset: { bindings: { ...preset.bindings, ...useKeyBindings(key, category) }, params: preset.params } }, "root")
			if (id) message.success(`Added ${blockRef(id)} to read the key ${visibleText(key)}`)
		}
		if (!id) return
		apps.showEditor()
		revealBlock(id)
	}

	/** Launching, clearing, loading a playbook or opening a run happens in the Editor, never out of sight. */
	function leaveApps() {
		if (appsView.value || approvalsView.value) apps.showEditor()
		libraryOpen.value = false
	}
	/** The library's "New playbook" and its back button: the editor as it is. */
	function closeLibrary() {
		libraryOpen.value = false
	}

	// D36: one path for every delete (the inspector's Delete, the Delete key), so references to it are cleared.
	function removeNode(id: string) {
		removeNodes([id])
	}
	// Clone a configured node (its bindings, params, for-each and notes: graphOps.duplicateBlockData) so the same
	// action can be applied to another entity without reconfiguring. The copy is offset, unrun, and selected.
	function duplicateNode(id: string) {
		const src = nodes.value.find(n => n.id === id)
		if (!src) return
		const nid = nanoid(6)
		const copied = duplicateBlockData(src.data)
		nodes.value.push({
			id: nid,
			type: "playbook",
			position: freeSpot({ x: src.position.x, y: src.position.y + CARD_BOX.h }, occupiedSpots(), CARD_BOX),
			data: {
				def: src.data.def,
				...copied,
				params: copied.params ?? {},
				result: null
			}
		})
		selectedId.value = nid
		// The clone is pushed without a name (never src's), so it is auto-named fresh and uniquely.
		ensureNames()
		if (src.data.def.type === "velociraptor_collect") loadCatalog()
		if (src.data.def.type === "copilot_action") loadActions()
		if (src.data.def.type === "subplaybook") loadPlaybookOptions()
	}
	function doClearAll() {
		// RB-30: a playbook, template or run still waiting (on the block library or its answer) never lands after a Clear
		canvasLoadSeq++
		leaveApps()
		nodes.value = []
		edges.value = []
		selectedId.value = null
		addAfterCtx.value = null
		blockMenu.value = null
		resetIdentity("new")
		placement.setAddIndex(0)
		resetRunState()
		loadPass = null
		nextTick(markClean)
		resetHistory()
	}
	// RB-4: anything that replaces the canvas (Clear, opening a library playbook, a starter or a Shuffle use-case
	// template) asks first when there are unsaved changes; a clean canvas goes straight ahead. Cancel (or closing the
	// dialog) changes nothing. The content is a plain string, which the dialog renders as text.
	function confirmDiscard<T>(opts: { title: string; content: string; positiveText: string }, proceed: () => T): T | undefined {
		if (!isDirty.value) return proceed()
		dialog.warning({
			...opts,
			negativeText: "Cancel",
			onPositiveClick: () => {
				proceed()
			}
		})
		return undefined
	}
	// Clearing the canvas is irreversible: when there are unsaved changes, confirm first (the same guard as
	// leaving the page); a clean canvas clears straight away.
	function clearAll() {
		confirmDiscard({ title: "Clear the playbook?", content: "You have unsaved changes. Clear the canvas and discard them?", positiveText: "Clear" }, doClearAll)
	}
	function onNodeClick({ node }: any) {
		selectBlock(node.id)
	}
	// Selects a block (or Start / End) and loads what its Configure tab lists. A click, a double-click and the card's
	// DE-5 action button all select through here.
	function selectBlock(id: string) {
		selectedId.value = id
		const picked = nodes.value.find(n => n.id === id)
		if (picked?.data.def.type === "velociraptor_collect") loadCatalog()
		if (picked?.data.def.type === "copilot_action") loadActions()
		if (picked?.data.def.type === "subplaybook") loadPlaybookOptions()
	}
	function isDecisionNode(id: string): boolean {
		return nodes.value.find(n => n.id === id)?.data.def.type === "decision"
	}
	// CF-7: whether a block can end in an error, so it offers a "Run on failure" handle (the backend's `can_fail`).
	function canFailNode(id: string): boolean {
		return nodes.value.find(n => n.id === id)?.data.def.can_fail === true
	}
	// Every real edge is built here from its `branch`: `type: "playbook"` routes it to PlaybookEdge.vue (the
	// arrow + the True/False pill), `sourceHandle` attaches a branch edge to the Decision's matching handle
	// (a plain edge falls to the default handle), and `data.branch` is what the custom edge renders. This is
	// the SOLE funnel for real edges (onConnect, setEdgeBranch, insertNodeOnEdge and loadPlaybook all call it),
	// so the extra fields are consistent while {source,target,branch} — all the backend sees — stays stable.
	// CF-7: a failure edge keeps its branch and leaves the block's "failure" handle; out of a block that can't fail
	// (no such handle) it stays a failure edge on the default handle, drawn and flagged as an issue.
	function brandEdge(e: FlowEdge): FlowEdge {
		const br = normalizeBranch(e.branch)
		return {
			id: e.id,
			source: e.source,
			target: e.target,
			branch: br,
			type: "playbook",
			sourceHandle: br === FAILURE_BRANCH && !canFailNode(e.source) ? undefined : br,
			markerEnd: MarkerType.ArrowClosed,
			data: { branch: br }
		}
	}

	// D11 drag state: the handle a connection drag left from, and whether it landed on a block (so its
	// onConnectEnd doesn't also open the block menu). Declared before onConnect, which sets `connectMade`.
	const connecting = ref<{ source: string; handle: string | null } | null>(null)
	const connectMade = ref(false)

	// A new connection: the "+"/drag/splice callers and native handle drops all pass through here. A refused
	// connection (self-loop, into Start, out of End, a cycle) warns and adds nothing; `connectMade` tells the
	// drag path that a drop landed on a block, so its onConnectEnd doesn't also open the block menu.
	// PB-11: whether `to` already depends on `from` through an edge, a binding or a for-each (the engine's dependency
	// map), so a drawn edge never closes a data cycle the server refuses (data_cycle)
	const reachesByData = (from: string, to: string) => descendantsOf(from, nodes.value, edges.value).has(to)
	function onConnect(params: any) {
		if (isTerminalId(params.source) || isTerminalId(params.target)) return
		const reason = connectionRefusal(params.source, params.target, edges.value, reachesByData)
		if (reason) {
			message.warning(reason)
			return
		}
		connectMade.value = true
		const branch = branchFor(params.source, params.sourceHandle, edges.value, isDecisionNode(params.source), canFailNode(params.source))
		edges.value.push(brandEdge({ id: nanoid(6), source: params.source, target: params.target, branch }))
	}

	// --- D11: connection-drag onto empty canvas, is-valid-connection, edge delete / insert -----------------
	// Vue Flow blocks an invalid drop silently; onConnectEnd recomputes the reason to name it to the analyst.
	// It is also asked about every edge the canvas is handed, and a refusal removes that edge from the playbook. Opening
	// one straight into Run sets the mode and the edges together, so it must not answer "no" for being read-only: Run
	// stops new connections with nodes-connectable.
	function isValidConnection(c: { source?: string | null; target?: string | null }): boolean {
		return !connectionRefusal(String(c.source ?? ""), String(c.target ?? ""), edges.value, reachesByData)
	}
	function onConnectStart(p: any) {
		connectMade.value = false
		connecting.value = p?.handleType === "source" ? { source: p.nodeId, handle: p.handleId ?? null } : null
	}
	function onConnectEnd(evt: any) {
		const c = connecting.value
		connecting.value = null
		if (!c || connectMade.value) return
		const pt = evt?.changedTouches?.[0] ?? evt
		const x = pt?.clientX
		const y = pt?.clientY
		if (typeof x !== "number" || typeof y !== "number") return
		const el = typeof document !== "undefined" ? (document.elementFromPoint(x, y) as Element | null) : null
		const nodeEl = el?.closest?.(".vue-flow__node") as HTMLElement | null
		if (nodeEl) {
			// Dropped on a block that is-valid-connection refused: say why, don't connect.
			const targetId = nodeEl.getAttribute("data-id") || ""
			const reason = targetId ? connectionRefusal(c.source, targetId, edges.value, reachesByData) : null
			if (reason) message.warning(reason)
			return
		}
		if (el?.closest?.(".vue-flow__pane")) {
			const position = flow ? flow.screenToFlowCoordinate({ x, y }) : undefined
			openBlockMenu({ x, y, source: c.source, branch: c.handle ?? undefined, position: position ?? undefined })
		}
	}
	function removeEdgeById(id: string) {
		edges.value = edges.value.filter(e => e.id !== id)
	}
	function openEdgeMenu(id: string, x: number, y: number) {
		const e = edges.value.find(e2 => e2.id === id)
		if (e) openBlockMenu({ x, y, source: e.source, spliceEdge: id })
	}

	// --- D11: the block menu (the "+", the connect-drag menu, the edge midpoint-insert) -------------------
	function openBlockMenu(opts: { id?: string; source?: string; x: number; y: number; branch?: string; position?: { x: number; y: number }; spliceEdge?: string }) {
		blockMenu.value = {
			x: opts.x,
			y: opts.y,
			source: opts.source ?? opts.id ?? "",
			branch: opts.branch,
			position: opts.position,
			spliceEdge: opts.spliceEdge
		}
	}
	function closeBlockMenu() {
		blockMenu.value = null
	}

	// The rows the menu shows, resolved from the node registry's catalogue entries so labels, descriptions,
	// icons and hues never drift: a `type` row reads its `node:<type>` entry (dropped when an older backend
	// doesn't offer it), Action/Playbook are fixed picker rows, Utility carries its three children.
	const blockMenuItems = computed<BlockMenuItem[]>(() => {
		const byKey = cat.model.value.byKey
		const resolveType = (row: { id: string; key: string; nodeType?: string }): BlockMenuItem | null => {
			const entry = row.nodeType ? byKey.get(`node:${row.nodeType}`) : undefined
			if (!entry || !row.nodeType) return null
			return {
				id: row.id,
				key: row.key,
				kind: "type",
				type: row.nodeType,
				label: entry.displayName,
				description: entry.description,
				icon: entry.icon,
				hue: entry.category
			}
		}
		const items: BlockMenuItem[] = []
		for (const row of BLOCK_MENU_ROWS) {
			if (row.kind === "picker") {
				const isAction = row.scope === "copilot_action"
				items.push({
					id: row.id,
					key: row.key,
					kind: "picker",
					scope: row.scope,
					label: isAction ? "Action" : "Playbook",
					description: isAction
						? "Run a CoPilot Action or Velociraptor artifact on the alert's entities."
						: "Run a saved playbook or starter template as one step.",
					icon: isAction ? "carbon:play-filled-alt" : "carbon:flow",
					hue: isAction ? "investigate" : "playbook"
				})
			} else if (row.kind === "submenu") {
				const children = (row.children || []).map(resolveType).filter((c): c is BlockMenuItem => !!c)
				if (children.length) {
					items.push({
						id: row.id,
						key: row.key,
						kind: "submenu",
						label: "Utility",
						description: "Extract an indicator, merge lists, or join values into text.",
						icon: "carbon:function",
						hue: "logic",
						children
					})
				}
			} else {
				const it = resolveType(row)
				if (it) items.push(it)
			}
		}
		return items
	})

	// The midpoint of a real edge (both ends are real blocks), where a spliced block is placed.
	function edgeMidpoint(e: FlowEdge): { x: number; y: number } {
		const s = nodes.value.find(n => n.id === e.source)
		const t = nodes.value.find(n => n.id === e.target)
		const sx = s?.position.x ?? 80
		const sy = s?.position.y ?? 60
		const tx = t?.position.x ?? sx
		const ty = t?.position.y ?? sy + CARD_BOX.h
		return { x: Math.round((sx + tx) / 2), y: Math.round((sy + ty) / 2) }
	}
	// Rebrand the new source→target edge to a Decision handle's branch (a picker chosen from a handle drag).
	function rebranchNewEdge(source: string, target: string, branch?: string) {
		if (!branch) return
		const e = edges.value.find(x => x.source === source && x.target === target)
		if (e) setEdgeBranch(e.id, branch)
	}
	// Insert a catalogue entry's block onto an edge: A→B becomes A→new (keeping A→B's branch and handle) and
	// new→B. Returns the new block's id. Both halves pass through brandEdge, so neither is left uncontrolled.
	function insertNodeOnEdge(edgeId: string, entry: CatalogEntry): string | null {
		const e = edges.value.find(x => x.id === edgeId)
		if (!e) return null
		const id = placement.addEntry(entry, { position: edgeMidpoint(e) })
		if (!id) return null
		const [a, b] = rewireThroughNode(e, id)
		edges.value = edges.value.filter(x => x.id !== e.id)
		edges.value.push(brandEdge({ id: nanoid(6), ...a }), brandEdge({ id: nanoid(6), ...b }))
		return id
	}
	// Place a catalogue entry's block for a menu/context, connected to its anchor with the right branch.
	function placeForContext(ctx: { source: string; branch?: string; position?: { x: number; y: number }; spliceEdge?: string }, entry: CatalogEntry): string | null {
		if (ctx.spliceEdge) return insertNodeOnEdge(ctx.spliceEdge, entry)
		if (ctx.position) {
			const id = placement.addEntry(entry, { position: ctx.position })
			if (id) onConnect({ source: ctx.source, target: id, sourceHandle: ctx.branch })
			return id
		}
		const id = placement.addEntry(entry, { after: ctx.source })
		if (id) rebranchNewEdge(ctx.source, id, ctx.branch)
		return id
	}
	// A menu row chosen: a direct block is placed now; a picker opens the Add browser anchored to this context.
	function chooseBlock(choice: { kind: "type"; type: string } | { kind: "picker"; scope: string }) {
		const bm = blockMenu.value
		if (!bm) return
		if (choice.kind === "type") {
			const entry = cat.model.value.byKey.get(`node:${choice.type}`)
			if (!entry) {
				message.warning("This block type is no longer offered")
				closeBlockMenu()
				return
			}
			placeForContext(bm, entry)
		} else {
			addAfterCtx.value = { source: bm.source, branch: bm.branch, position: bm.position, spliceEdge: bm.spliceEdge }
			selectedId.value = null
			ws.reveal("left")
		}
		closeBlockMenu()
	}
	function clearAddAfter() {
		addAfterCtx.value = null
		selectedId.value = null
	}
	// --- Decision branch labelling (SOAR multi-branch) --------------------------
	function outgoingEdges(id: string): FlowEdge[] {
		return edges.value.filter(e => e.source === id)
	}
	function edgeTargetLabel(e: FlowEdge): string {
		return `→ ${blockRef(e.target)}`
	}
	function setEdgeBranch(edgeId: string, value: string) {
		const branch = value === "__none__" ? undefined : value
		edges.value = edges.value.map(e => (e.id === edgeId ? brandEdge({ ...e, branch }) : e))
	}
	const EDGE_BRANCH_OPTIONS = [
		{ label: "always (plain)", value: "__none__" },
		{ label: "if TRUE", value: "true" },
		{ label: "if FALSE", value: "false" }
	]

	// --- binding editors -------------------------------------------------------
	function bindingSelectValue(node: FlowNode, name: string): string {
		const b = node.data.bindings[name]
		if (b && typeof b === "object" && "entity" in b) return b.entity
		if (b && typeof b === "object" && "node" in b) return `${NODE_PREFIX}${(b as { node: string }).node}`
		if (b && typeof b === "object" && "item" in b) return ITEM_BINDING
		return "__literal__"
	}
	function onBindSelect(node: FlowNode, name: string, value: string) {
		if (value === "__literal__") node.data.bindings[name] = ""
		else if (value === ITEM_BINDING) node.data.bindings[name] = { item: "" }
		// CF-8: re-picking the source block keeps the slot's optional / default ("if it didn't run" belongs to the input)
		else if (value.startsWith(NODE_PREFIX))
			node.data.bindings[name] = { node: value.slice(NODE_PREFIX.length), path: "", ...optionalKeys(node.data.bindings[name]) }
		else node.data.bindings[name] = { entity: value }
	}
	function isItemRef(node: FlowNode, name: string): boolean {
		const b = node.data.bindings[name]
		return !!(b && typeof b === "object" && "item" in b)
	}
	function itemRefPath(node: FlowNode, name: string): string {
		const b = node.data.bindings[name]
		return b && typeof b === "object" && "item" in b ? ((b as { item?: string }).item ?? "") : ""
	}
	function setItemRefPath(node: FlowNode, name: string, value: string) {
		if (isItemRef(node, name)) node.data.bindings[name] = { item: value }
	}
	// --- for-each (run a block once per item of an upstream list) ----------------
	function foreachNodeOptions(node: FlowNode) {
		const opts: { label: string; value: string; disabled?: boolean }[] = upstreamCandidates(node).map(n => ({
			label: `Output of ${blockRef(n.id)}`,
			value: n.id
		}))
		// A loop already set on a block that is now downstream (a cycle) stays listed, flagged and not pickable, so the
		// select reads its name instead of a bare id and the analyst can clear it.
		const current = node.data.foreach?.node
		if (current && !opts.some(o => o.value === current) && nodes.value.some(n => n.id === current)) {
			opts.push({ label: `Output of ${blockRef(current)} (creates a loop: pick another)`, value: current, disabled: true })
		}
		return opts
	}
	function setForeachNode(node: FlowNode, value: string | null) {
		node.data.foreach = value ? { node: value, path: node.data.foreach?.path || "items" } : null
		// Dropping the loop: revert any "current item" bindings to a literal so they don't dangle.
		if (!value) {
			for (const [k, b] of Object.entries(node.data.bindings)) {
				if (b && typeof b === "object" && "item" in b) node.data.bindings[k] = ""
			}
		}
	}
	function setForeachPath(node: FlowNode, value: string) {
		if (node.data.foreach) node.data.foreach = { ...node.data.foreach, path: value }
	}
	// The loop's source in full ("← <label>:<path>"), since the select trigger cuts long block labels.
	function foreachText(node: FlowNode): string {
		const f = node.data.foreach
		return f ? bindingText({ node: f.node, path: f.path ?? "" }, nodeLabels.value, entities).text : ""
	}
	function isNodeRef(node: FlowNode, name: string): boolean {
		const b = node.data.bindings[name]
		return !!(b && typeof b === "object" && "node" in b)
	}
	function nodeRefPath(node: FlowNode, name: string): string {
		const b = node.data.bindings[name]
		return b && typeof b === "object" && "path" in b ? ((b as { path?: string }).path ?? "") : ""
	}
	function setNodeRefPath(node: FlowNode, name: string, value: string) {
		const b = node.data.bindings[name]
		if (!b || typeof b !== "object" || !("node" in b)) return
		const next: PlaybookNodeRef = { ...b, path: value }
		// CF-8: block_status / block_error resolve for a block that ran or failed: optional changes nothing there
		node.data.bindings[name] = isMetaPath(value) || isDeepMetaPath(value) ? withOptional(next, false) : next
	}
	// --- CF-8: optional bindings (read a default when the source block didn't run) -----------------------------
	/** Turns an input's block-output binding optional, or back (both keys removed: the saved JSON is the old graph's). */
	function setNodeRefOptional(node: FlowNode, name: string, on: boolean) {
		const b = node.data.bindings[name]
		if (b && typeof b === "object" && "node" in b) node.data.bindings[name] = withOptional(b, on)
	}
	/** Sets an optional binding's default as typed ('' removes it: the engine then reads ''). */
	function setNodeRefDefault(node: FlowNode, name: string, text: string) {
		const b = node.data.bindings[name]
		if (b && typeof b === "object" && "node" in b && b.optional === true) node.data.bindings[name] = withDefault(b, text)
	}
	/** Clears stray optional / default keys (an import's, or on an input that offers no switch). */
	function clearNodeRefOptional(node: FlowNode, name: string) {
		const b = node.data.bindings[name]
		if (b && typeof b === "object" && "node" in b) node.data.bindings[name] = withOptional(b, false)
	}
	// --- SOAR datapath picker: bind an input to a field of the upstream block's output ----------
	const DATAPATH_WHOLE = "__whole__"
	// The output fields declared by the node this input's NodeRef points at.
	function nodeRefTargetFields(node: FlowNode, name: string): string[] {
		const b = node.data.bindings[name]
		if (!b || typeof b !== "object" || !("node" in b)) return []
		const target = nodes.value.find(n => n.id === (b as { node: string }).node)
		return target?.data.def.output_fields || []
	}
	function datapathOptions(node: FlowNode, name: string) {
		return [{ label: "whole output", value: DATAPATH_WHOLE }, ...nodeRefTargetFields(node, name).map(f => ({ label: f, value: f }))]
	}
	// Which option is selected: whole output (empty path), a declared field, or null (a custom path the
	// free-text field holds, so the select shows its placeholder).
	function datapathSelectValue(node: FlowNode, name: string): string | null {
		const path = nodeRefPath(node, name)
		if (!path) return DATAPATH_WHOLE
		return nodeRefTargetFields(node, name).includes(path) ? path : null
	}
	function onDatapathSelect(node: FlowNode, name: string, value: string) {
		setNodeRefPath(node, name, value === DATAPATH_WHOLE ? "" : value)
	}
	function literalValue(node: FlowNode, name: string): string {
		const b = node.data.bindings[name]
		return typeof b === "string" ? b : ""
	}
	function setLiteral(node: FlowNode, name: string, value: string) {
		node.data.bindings[name] = value
		// Setting the block's identifier input (a shell / quarantine select) re-slugs its auto name.
		if (name === own(IDENTIFIER_INPUT, node.data.def.type)?.input) refreshAutoName(node)
	}

	// --- Phase 2: Velociraptor collect catalogue -------------------------------
	// The catalogue loads every answer at mount; these are no-ops once it has them.
	function loadCatalog() {
		cat.load("artifacts")
	}
	const artifactSelectOptions = computed(() => {
		let list = catalog.value
		if (catalogOsFilter.value) list = list.filter(a => a.os === catalogOsFilter.value)
		const byCat: Record<string, CatalogArtifact[]> = {}
		for (const a of list) (byCat[a.category] ||= []).push(a)
		return Object.keys(byCat)
			.sort()
			.map(cat => ({
				type: "group",
				label: cat,
				key: cat,
				children: byCat[cat].sort((x, y) => x.label.localeCompare(y.label)).map(a => ({ label: a.label, value: a.name }))
			}))
	})
	function isVeloArtifactInput(node: FlowNode, inp: PlaybookNodeInputDef): boolean {
		return node.data.def.type === "velociraptor_collect" && inp.name === "artifact_name"
	}
	function isVeloParamsInput(node: FlowNode, inp: PlaybookNodeInputDef): boolean {
		return node.data.def.type === "velociraptor_collect" && inp.name === "parameters"
	}
	function currentArtifact(node: FlowNode): string {
		return literalValue(node, "artifact_name")
	}
	function artifactDef(name: string): CatalogArtifact | undefined {
		return catalog.value.find(a => a.name === name)
	}
	function selectedArtifactParams(node: FlowNode): CatalogParam[] {
		return artifactDef(currentArtifact(node))?.parameters || []
	}
	function onSelectArtifact(node: FlowNode, name: string | null) {
		node.data.bindings.artifact_name = name || ""
		node.data.params = {}
		node.data.bindings.parameters = ""
		refreshAutoName(node)
	}
	function paramValue(node: FlowNode, pname: string): string {
		return node.data.params?.[pname] ?? ""
	}
	function setParam(node: FlowNode, pname: string, value: string) {
		node.data.params = { ...(node.data.params || {}), [pname]: value }
		node.data.bindings.parameters = veloParamsJson(node.data.params)
	}

	// --- CoPilot Actions catalogue (the copilot_action node) -------------------
	function loadActions() {
		cat.load("actions")
	}
	const actionSelectOptions = computed(() => {
		let list = actionCatalog.value
		if (actionTechFilter.value) list = list.filter(a => a.technology === actionTechFilter.value)
		const byTech: Record<string, CopilotActionItem[]> = {}
		for (const a of list) (byTech[a.technology || "Other"] ||= []).push(a)
		return Object.keys(byTech)
			.sort()
			.map(tech => ({
				type: "group",
				label: tech,
				key: tech,
				children: byTech[tech].sort((x, y) => x.name.localeCompare(y.name)).map(a => ({ label: a.name, value: a.name }))
			}))
	})
	function isCopilotActionInput(node: FlowNode, inp: PlaybookNodeInputDef): boolean {
		return node.data.def.type === "copilot_action" && inp.name === "action_name"
	}
	function isCopilotActionParamsInput(node: FlowNode, inp: PlaybookNodeInputDef): boolean {
		return node.data.def.type === "copilot_action" && inp.name === "parameters"
	}
	function currentAction(node: FlowNode): string {
		return literalValue(node, "action_name")
	}
	function actionDef(name: string): CopilotActionItem | undefined {
		return actionCatalog.value.find(a => a.name === name)
	}
	function selectedActionDesc(node: FlowNode): string {
		return actionDef(currentAction(node))?.description || ""
	}
	function selectedActionParams(node: FlowNode): CopilotActionParam[] {
		return actionDef(currentAction(node))?.parameters || []
	}
	// Picking an action fills its parameter defaults, exactly as adding it from Apps & Actions does.
	function onSelectAction(node: FlowNode, name: string | null) {
		node.data.bindings.action_name = name || ""
		node.data.params = name ? actionDefaultParams(actionDef(name)) : {}
		node.data.bindings.parameters = actionParamsJson(node.data.params)
		refreshAutoName(node)
	}
	// CoPilot Actions take a flat {name: value} parameter object (not the velo env shape).
	function setActionParam(node: FlowNode, pname: string, value: string) {
		node.data.params = { ...(node.data.params || {}), [pname]: value }
		node.data.bindings.parameters = actionParamsJson(node.data.params)
	}

	// --- launch + poll ---------------------------------------------------------
	const runId = ref<string | null>(null)
	let pollTimer: ReturnType<typeof setTimeout> | null = null
	// D27: one poller per open run. stopPolling bumps `pollGen`, so an answer read for a superseded poll (another
	// run opened, a decision fenced it, the builder unmounted) is dropped instead of painted; `pollActive` says a
	// poller is armed for the open run; `runViewSeq` moves whenever the run on screen changes (a launch, a reopen,
	// a reset), so a late launch or reopen answer never replaces a newer view.
	let pollGen = 0
	let pollActive = false
	let runViewSeq = 0
	// CF-D1: the slow read of a run that waits on a person (WAITING_POLL_MS), so a decision made from another session
	// shows here. Separate from pollTimer on purpose: `pollActive` stays false while only this is armed, so the
	// expiry and lock reads (onApprovalExpired, lockTimer) behave exactly as before. It never decides anything.
	let waitTimer: ReturnType<typeof setTimeout> | null = null
	// D27/D28: the one decision in flight (approve, deny, withdraw or a prompt answer, with the option chosen); another
	// click waits for it (and is told so). D33/D34: a cancel, a resume (run-level: nodeId '') and a settle (the option is
	// the outcome) share the same lock, so only one action is ever sent at a time and the poller is fenced for it.
	// SB-3: a check of a Shuffle block in Shuffle ("shuffle_check") shares the same lock.
	type DecisionKind = "approve" | "deny" | "withdraw" | "respond" | "settle" | "cancel" | "resume" | "shuffle_check"
	const deciding = ref<{ nodeId: string; kind: DecisionKind; option?: string } | null>(null)
	const approvingId = computed(() => {
		const d = deciding.value
		return d && (d.kind === "approve" || d.kind === "deny" || d.kind === "withdraw") ? d.nodeId : null
	})
	const respondingId = computed(() => (deciding.value?.kind === "respond" ? deciding.value.nodeId : null))
	// D29: the refusal each awaiting block's card shows (a drift to acknowledge, a target that changed, a lock, the
	// approver cap), kept until the block moves on. Always replaced, never mutated.
	const approvalNotices = shallowRef(new Map<string, ApprovalNotice>())
	// SB-3: the answer of the last check in Shuffle per block (the server's own text), shown in the block's recovery
	// card while the block is as it was read then (same run, status and attempt). Always replaced, never mutated.
	const shuffleCheckNotes = shallowRef(new Map<string, ShuffleCheckNote>())
	// D29: the expiries already refreshed once (run, block, deadline), so an expired card asks the server once.
	const expiryRefreshed = new Set<string>()
	// Section 1.2 critical-asset confirmation modal state: the attempt it confirms (its self-approval kept) and its host.
	// D38: an approval from the queue carries `resend`, which sends it for its own run with the typed hostname.
	const criticalConfirm = ref<{ attempt: ApprovalAttempt; host: string; resend?: (typed: string) => void } | null>(null)
	const criticalTyped = ref("")
	// When the live run state was last read (a poll or a reopen). diffRun stamps any entry whose own timing
	// is absent with this, so the Debugger log never calls a clock of its own (keeping diffRun pure).
	const lastPollAt = ref(Date.now())
	// D27: the poller gave up reading the open run (after MAX_POLL_FAILURES reads in a row failed): the approval card
	// says the result won't appear by itself and offers a Refresh (refreshRun). Cleared by any read that answers.
	const pollLost = ref(false)
	// CF-D1: the waiting banner's state: a Refresh being read (its button spins) and the last read of a waiting run
	// that failed after its retries (the banner says so, and that it is tried again in 30 seconds). Cleared by any read.
	const waitRefreshing = ref(false)
	const waitReadFailed = ref(false)
	// RB-28D: the open run's read answered 404: the caller may no longer view it (RB-28: their customers or alert tags
	// changed, or they only shared the launcher's name). Nothing reads it again, its decision cards and controls go,
	// and the run view says so; the canvas stays as it was. Cleared by any other run opened or launched, a reset, or a
	// reopen of the same run that answers.
	const runUnavailable = ref<RunUnavailableNotice | null>(null)
	const runUnavailableNotice = computed(() => {
		const u = runUnavailable.value
		return u && runId.value && u.runId === runId.value ? u : null
	})
	// RB-28D: what the approvals queue does when the open run goes (bound once the queue exists, below).
	let onRunGone: (() => void) | null = null
	// A launch whose run view a reopen took over: how to put back the view it replaced, should that reopen fail
	// before painting anything (else the builder stays "running" with every block Pending and nothing polling).
	let supersededLaunch: { restore: () => void } | null = null

	// --- reopened-run replay (D17): the run currently shown as a replay, when its graph was recorded ---------
	// `replayRunId` is the run being viewed (null on a live or fresh canvas); `replayFrom` its launch time;
	// `replayWiring` whether its graph was recorded (so the edges/bindings on screen are the run's real wiring,
	// not a bare grid of its blocks).
	const replayRunId = ref<string | null>(null)
	const replayFrom = ref<string | null>(null)
	const replayWiring = ref(false)

	// --- Data pane view state (D07): the active tab and the pinned block, kept here (not in DataPanel.vue)
	// so folding the Data pane to its rail, which unmounts it, doesn't drop the analyst's tab and pin. Declared
	// before openRun (which lands on the Debugger tab) so it is read after its declaration (ts/no-use-before-define).
	const dataTab = ref<"results" | "logs" | "debugger">("results")
	const dataPinnedId = ref<string | null>(null)

	// The approver roles per node type (the type's required scopes), for the Debugger log's approval entries.
	function scopesByType(): Record<string, string[]> {
		return Object.fromEntries(nodeTypes.value.map(t => [t.type, t.required_scopes || []]))
	}

	// One snapshot of the current run for the log, built from each block's own result (updated by applyRunNodes
	// on EVERY path — poll, replay, approve, deny, respond — so an approval/prompt transition flows into the log
	// with no extra wiring). Null before a run.
	const logSnapshot = computed<RunSnapshot | null>(() => {
		if (!runId.value) return null
		const st = runStatus.value
		// D24: a sub-playbook block's rolled-up result is swapped for its inner blocks' own (the exit joins left out), so
		// the log shows the inner block that awaits, never a made-up row for the block itself.
		const nodeRuns = nodes.value.flatMap(n => {
			const r = n.data.result
			if (!r) return []
			if (isRollup(r)) return (innerByBlock.value.get(n.id) ?? []).filter(i => !i.synthetic).map(i => i.run)
			return [r]
		})
		return {
			run_id: runId.value,
			status: st?.status ?? (running.value ? "running" : "completed"),
			dry_run: runDry.value,
			created_at: st?.created_at ?? null,
			completed_at: st?.completed_at ?? null,
			node_count: st?.node_count ?? nodes.value.length,
			ok_count: st?.ok_count ?? 0,
			nodes: nodeRuns,
			// PB-10: the run's own entity values (its status's), never Run inputs edited since; the builder's only before
			// the run's first status
			entities: viewedRunEntities(st, entities),
			pollTime: lastPollAt.value
		}
	})
	// The whole log, reconstructed from the single final snapshot each render (deterministic, unmount-safe, and
	// exactly what a reopened run needs). Approvals appear because the snapshot reads each block's result, which
	// applyRunNodes updates on the approve/deny/respond paths too.
	const runLog = computed(() =>
		logSnapshot.value ? diffRun(null, logSnapshot.value, { pollTime: lastPollAt.value, labels: runLabels.value, scopes: scopesByType() }) : []
	)

	// "Post summary" reads the run's own alert, never only the builder's URL (see summaryPost.ts).
	const summaryState = computed<SummaryRunState>(() => ({
		runId: runId.value,
		runAlertId: runAlertId.value,
		runCustomer: runCustomer.value,
		builderAlertId: launchedAlertId.value,
		running: running.value,
		dryRun: runDry.value,
		// CF-5: the server's view of the run, so "posted" survives a reload and another session.
		runStatus: runStatus.value?.status ?? null,
		inFlight: runStatus.value?.in_flight ?? 0,
		posted: runStatus.value?.summary_posted ?? null
	}))
	// RB-28D: a run the analyst may no longer view offers no Post summary (the server would refuse it); a summary
	// already posted is still said.
	const summaryButton = computed(() => {
		const s = summaryButtonState(summaryState.value)
		return s === "ready" && runUnavailableNotice.value ? "hidden" : s
	})
	const summaryButtonLabel = computed(() => summaryButtonText(summaryButton.value, summaryState.value.posted))
	// The posted record's tooltip (alert and UTC time), shown beside the "Summary posted by X at T" text.
	const summaryPostedHint = computed(() => (summaryButton.value === "posted" ? summaryPostedTitle(runAlertId.value, summaryState.value.posted) : ""))

	function applyRunMeta(st: { dry_run?: boolean; alert_id?: number | null; customer_code?: string | null }) {
		runDry.value = !!st.dry_run
		runAlertId.value = st.alert_id ?? null
		runCustomer.value = st.customer_code ?? null
	}

	function clearWaitTimer() {
		if (waitTimer) {
			clearTimeout(waitTimer)
			waitTimer = null
		}
	}

	function stopPolling() {
		if (pollTimer) {
			clearTimeout(pollTimer)
			pollTimer = null
		}
		clearWaitTimer()
		pollGen++
		pollActive = false
		waitRefreshing.value = false
	}

	// Forget the current run entirely — its status (with its summary-posted record), id, per-node results and the
	// run's own alert/customer — and stop any poll in flight. Used when the canvas is cleared or a different
	// playbook is loaded, so the End anchor and panel never show a past run's outcome for a playbook that was
	// never launched (and Post summary can't post that run's summary from here).
	function resetRunState() {
		stopPolling()
		// DE-2: the cards shrink back without their results, so the terminals stop reserving result-sized room.
		// The load pass (loadPass) is left alone: a load sets it after calling this.
		resetMeasurements()
		runViewSeq++
		running.value = false
		runStatus.value = null
		runId.value = null
		runNodes.value = []
		runDry.value = false
		runAlertId.value = null
		runCustomer.value = null
		replayRunId.value = null
		replayFrom.value = null
		replayWiring.value = false
		approvalNotices.value = new Map()
		shuffleCheckNotes.value = new Map()
		criticalConfirm.value = null
		pollLost.value = false
		waitReadFailed.value = false
		runUnavailable.value = null
		supersededLaunch = null
	}
	// A refusal notice or a critical-asset prompt belongs to the run it was read for.
	watch(runId, id => {
		// RB-28D: another run opened or launched is read normally (a notice already set for the new run itself stays)
		if (runUnavailable.value?.runId !== id) runUnavailable.value = null
		approvalNotices.value = new Map()
		shuffleCheckNotes.value = new Map()
		criticalConfirm.value = null
		// D24: a focused inner row belongs to the run it was clicked in, never to the next one.
		innerFocusId.value = null
	})

	// Each canvas block takes its own row; a sub-playbook block (which the server sends no row for, D24) takes the
	// rollup of its inner rows, or settles empty when it expanded to nothing.
	function applyRunNodes(nodeRuns: PlaybookNodeRun[], st: PlaybookRunStatusResponse) {
		const byId = new Map(nodeRuns.map(r => [r.node_id, r]))
		const inner = gatherInnerRuns(
			nodes.value.map(n => ({ id: n.id, type: n.data.def.type })),
			nodeRuns,
			{ graph: st.graph ?? null, runOpen: runIsOpen(st.status), riskOf: riskOfType }
		)
		const names = nodeLabels.value
		const label = (ir: { run: PlaybookNodeRun }) => innerLabel(ir.run, typeLabels.value, outerNamesOf(ir.run.node_id, names))
		const live = st.status === "running" || inFlight(st) > 0
		const at = nodeRuns[0]?.received_at ?? Date.now()
		nodes.value = nodes.value.map(n => {
			const exact = byId.get(n.id)
			if (exact) return { ...n, data: { ...n.data, result: exact } }
			if (n.data.def.type !== "subplaybook") return n
			const entries = inner.get(n.id)
			if (entries?.length) return { ...n, data: { ...n.data, result: rollupResult(n.id, entries, { live, receivedAt: at, label, dryRun: st.dry_run === true }) } }
			const cur = n.data.result
			if (cur && !isRollup(cur) && cur.status === "pending" && nodeRuns.length > 0) {
				return { ...n, data: { ...n.data, result: emptySubResult(n.id, at) } }
			}
			return n
		})
	}

	function setNotice(nodeId: string, notice: ApprovalNotice | null) {
		const next = new Map(approvalNotices.value)
		if (notice) next.set(nodeId, notice)
		else next.delete(nodeId)
		approvalNotices.value = next
	}

	// Each node result stamped with when it was received (client-only `received_at`), so its seconds-left is always
	// counted from the read it came with, even once an older result is restored (a refused launch, D29).
	function stampReceived(nodeRuns: PlaybookNodeRun[] | null | undefined, at: number): PlaybookNodeRun[] {
		return (nodeRuns || []).map(n => ({ ...n, received_at: at }))
	}

	// The rows a read of the run paints: stamped, a block still behind an open one not started (rowsAsShown), and in the
	// order the run goes (stepOrder, over its own graph), so the timeline, the ◀ ▶ stepping and the expanded run agree. What
	// the server recorded stays in `runStatus` (Cancel and the recovery banner count from it).
	function shownRows(st: PlaybookRunStatusResponse, at: number): PlaybookNodeRun[] {
		const types = new Map([...(st.nodes || []).map(n => [n.node_id, n.node_type] as const), ...(st.graph?.nodes || []).map(n => [n.id, n.type] as const)])
		const rows = rowsAsShown(stampReceived(st.nodes, at), st.graph, {
			runOpen: runIsOpen(st.status),
			isChange: id => riskOfType(types.get(id) ?? "") === "change"
		})
		if (!Array.isArray(st.graph?.nodes)) return rows
		const byId = new Map(rows.map(r => [r.node_id, r]))
		const flow = [...runDependencies(st.graph)].flatMap(([target, sources]) => [...sources].map(source => ({ source, target })))
		const timeOf = (id: string) => isoMs(byId.get(id)?.started_at ?? byId.get(id)?.finished_at)
		return stepOrder([...byId.keys()], flow, timeOf).flatMap(id => byId.get(id) ?? [])
	}

	// One read of the run, painted everywhere it shows: the canvas, the timeline, the End block and the log. A
	// notice stays only beside a block still awaiting approval, or (RB-6) a prompt refused for a changed endpoint mode
	// while the run still says its mode changed (switched back, the prompt's options come back), or (RB-29D) a prompt whose
	// answer wasn't saved while it still waits.
	function paintRun(st: PlaybookRunStatusResponse) {
		const at = Date.now()
		lastPollAt.value = at
		pollLost.value = false
		waitRefreshing.value = false
		waitReadFailed.value = false
		applyRunMeta(st)
		runStatus.value = st
		const stamped = shownRows(st, at)
		runNodes.value = stamped
		applyRunNodes(stamped, st)
		if (approvalNotices.value.size) {
			const modeChanged = !!runModeChanged(st)
			const rowStatus = new Map((st.nodes || []).map(n => [n.node_id, n.status]))
			// RB-29D: a "wasn't saved" notice stays while its prompt still waits (answered, or moved on, it goes)
			const kept = new Map(
				[...approvalNotices.value].filter(([id, notice]) => {
					const status = rowStatus.get(id)
					if (status === "awaiting_approval") return true
					return status === "awaiting_prompt" && (modeChanged || notice.kind === "unsaved")
				})
			)
			if (kept.size !== approvalNotices.value.size) approvalNotices.value = kept
		}
	}

	// The toast when a live run stops being live, typed by how it ended (a failed run is never a green success);
	// its content adds an "Open run log" affordance (a render failure never breaks the poll flow).
	function announceDone(st: PlaybookRunStatusResponse) {
		const { type, text } = runDoneView(st, changeTypes.value)
		const show = message[type]
		try {
			// as the content (Naive's `render` would replace the whole toast, its card and icon included)
			const link = { type: "button", class: "rb-toast-link", style: { textDecoration: "underline", cursor: "pointer" }, onClick: () => openDebugger() }
			show(() => h("span", [`${text}. `, h("button", link, "Open run log")]), { duration: 5000 })
		} catch {
			show(text)
		}
	}

	// CF-D1: read the open run again in WAITING_POLL_MS while it waits on a person (an approval or an answer someone may
	// give from their own session). Armed only while the page is visible (onRunVisibility re-arms it); the read is a
	// plain pollRun (a GET), fenced like any poll, and nothing is ever decided from here.
	function armWaitPoll(id: string) {
		// RB-28D: a run the caller may no longer view is never read again (a reopen that answers clears this)
		if (runUnavailable.value?.runId === id) return
		clearWaitTimer()
		if (!pageVisible()) return
		const gen = pollGen
		waitTimer = setTimeout(() => {
			waitTimer = null
			if (gen !== pollGen || runId.value !== id || pollActive) return
			// A decision of this page's own is in flight: it reads the run itself; wait another round.
			if (deciding.value) {
				armWaitPoll(id)
				return
			}
			pollRun(id)
		}, WAITING_POLL_MS)
	}

	// RB-28D: the open run answered 404: stop reading it (the poller and the wait timer), drop its decision state (the
	// cards and Cancel read runUnavailableNotice), and say so. The canvas, its results and the run's status stay as
	// they were; nothing is decided and no toast is shown (the run view carries the notice).
	function markRunUnavailable(id: string, notice: RunUnavailableNotice) {
		if (runId.value !== id) return
		stopPolling()
		running.value = false
		pollLost.value = false
		waitReadFailed.value = false
		approvalNotices.value = new Map()
		shuffleCheckNotes.value = new Map()
		// Only this run's critical-asset prompt: the approvals queue opens the same modal for another run's approval,
		// which this run going away must not close under the analyst typing its hostname.
		if (criticalConfirm.value?.attempt.runId === id) criticalConfirm.value = null
		runUnavailable.value = notice
		// The approvals queue lists this run's decisions too: read it again now rather than at its next 30-second poll.
		onRunGone?.()
	}

	// D27: poll the open run. One poller at a time (this one replaces any other), and an answer that arrives after
	// it was superseded is dropped. It keeps the run live while it runs (or a block is still running), reads a few
	// times more after a decision (`settleFloor`) and while a deny or withdraw resumes, then stops. The completion
	// toast fires only when a live run ends; a settle or refresh poll that fails says nothing.
	function pollRun(id: string, opts: { delay?: number; settleFloor?: number } = {}) {
		// RB-28D: every path that reads the open run comes through here (a visibility re-arm, the lock timer, an expiry,
		// Refresh, the queue, a refused decision, a refused launch's restore): a gone run is never read again. Before
		// stopPolling, so a guarded call never fences a legitimate poller.
		if (runUnavailable.value?.runId === id) return
		stopPolling()
		const gen = pollGen
		pollActive = true
		const settleFloor = opts.settleFloor ?? 0
		const current = () => gen === pollGen && runId.value === id
		// Reads that failed in a row: a blip (a backend restart, the network) is read again with a back-off before the
		// poller gives up; giving up says so, on the card too (pollLost), instead of a result promised but never read.
		let failures = 0
		async function tick(attempt: number) {
			pollTimer = null
			if (!current()) return
			try {
				const res = await Api.playbooks.runStatus(id)
				if (!current()) return
				failures = 0
				const st = res.data
				paintRun(st)
				const verdict = pollVerdict(st, attempt, settleFloor)
				const was = running.value
				running.value = verdict === "poll"
				// the run stopped being live (it ended, or now waits on a person): say how it went, once
				if (was && !running.value) announceDone(st)
				if (verdict !== "stop") {
					pollTimer = setTimeout(tick, pollDelay(attempt), attempt + 1)
					return
				}
				pollActive = false
				// CF-D1: a decision is open and only a person moves the run on: keep reading it, slowly.
				if (waitingOnPerson(st)) armWaitPoll(id)
			} catch (err: unknown) {
				if (!current()) return
				// RB-28D: only a 404 says the caller may no longer view the run; a network error or a 5xx is retried below
				const gone = readRunUnavailable(err, id)
				if (gone) {
					markRunUnavailable(id, gone)
					return
				}
				failures++
				if (failures < MAX_POLL_FAILURES) {
					pollTimer = setTimeout(tick, pollRetryDelay(failures), attempt)
					return
				}
				pollActive = false
				waitRefreshing.value = false
				// CF-D1: a run still waiting on a person (as last read) is tried again at the slow pace; a blip never ends it,
				// and the waiting banner says the read failed (a Refresh that got nothing is never silent).
				if (waitingOnPerson(runStatus.value)) {
					waitReadFailed.value = true
					armWaitPoll(id)
				}
				// Only a live view (running, or an approved action running) has a result to lose; a refresh poll says nothing.
				const inFlightNow = runNodes.value.some(n => n.status === "running")
				if (running.value || inFlightNow) {
					running.value = false
					pollLost.value = true
					message.error("Lost contact with the run — refresh it, or reopen it from Recent runs to see the result")
				}
			}
		}
		if (opts.delay) pollTimer = setTimeout(tick, opts.delay, 0)
		else tick(0)
	}

	async function launch(dryRun = false) {
		// RB-3: never launch against an alert whose context hasn't answered yet (its id, customer and entities aren't set)
		if (alertLoading.value) {
			message.warning("Wait for the alert to finish loading")
			return
		}
		leaveApps()
		mode.value = "run"
		// the inputs are sent: the pane gives its room to the timeline (one line still says what the run acts on)
		runInputsOpen.value = false
		// D22: the run view as it was, restored exactly when the launch is refused (no run was created).
		const before = {
			results: new Map(nodes.value.map(n => [n.id, n.data.result ?? null])),
			runNodes: runNodes.value,
			runStatus: runStatus.value,
			runDry: runDry.value,
			runAlertId: runAlertId.value,
			runCustomer: runCustomer.value,
			running: running.value,
			runId: runId.value,
			replayRunId: replayRunId.value,
			replayFrom: replayFrom.value,
			replayWiring: replayWiring.value,
			polling: pollActive || running.value,
			lastPollAt: lastPollAt.value,
			pollLost: pollLost.value,
			// RB-28D: a refused launch puts the gone run's notice back (and so never reads it again)
			unavailable: runUnavailable.value
		}
		stopPolling()
		runUnavailable.value = null
		// DE-2: a run takes the canvas, so a load's pending "saved" check never judges result-grown cards.
		loadPass = null
		// D27: this launch is the run view now; a reopen that answers later replaces it, and it never replaces a newer one.
		const viewSeq = ++runViewSeq
		// Should a reopen take this view over and then fail before painting, it puts back the view this launch replaced.
		supersededLaunch = { restore: restoreRunView }
		// A launch is never a replay: drop any reopened-run framing so the Debugger shows this live run.
		replayRunId.value = null
		replayFrom.value = null
		replayWiring.value = false
		running.value = true
		runDry.value = dryRun
		lastPollAt.value = Date.now()
		// A fresh run has no status yet: the End block shows "running" until the first poll answers.
		runStatus.value = null
		// Until the run's status answers, its alert is the one it is launched from.
		runAlertId.value = launchedAlertId.value
		runCustomer.value = customerCode.value || null
		// mark every node pending so the canvas shows the run starting
		nodes.value = nodes.value.map(n => ({
			...n,
			data: { ...n.data, result: { node_id: n.id, node_type: n.data.def.type, status: "pending", summary: "" } }
		}))
		runNodes.value = nodes.value.map(n => ({ node_id: n.id, node_type: n.data.def.type, status: "pending", summary: "" }))
		// CF-D1: the playbook's identity and the canvas as launched (positions, flow direction), so Recent runs and the
		// approvals queue name it and a reopened run lays out as launched (R19). The pending marks
		// just painted don't move a block, so these are the positions on screen.
		const graph = { ...runGraphPayload(), meta: { layout: { direction: layoutDirection.value } } }
		const positions = canvasPositions(nodes.value)
		// D22: the canvas this launch is judged on, and its answer's token.
		const basis = currentBasis()
		const seq = ++issueSeq
		try {
			const res = await Api.playbooks.run({ ...runContext(), ...launchIdentity(loadedId.value, pbName.value || reopenedName), graph, positions }, dryRun)
			// The launch passed validation, so any error mark left is stale; warnings stay, re-labelled as the
			// launch's so they never read as a clean Validate.
			// SBD-3: a launch may answer with warnings (e.g. Shuffle refusing runs): listed with the issues as server text,
			// never blocking (the run still polls).
			const warned = launchWarnings(res.data?.warnings)
			if (seq === issueSeq) {
				const next = afterLaunchAnswer(serverIssues.value, carriedWarnings.value, warned, basis)
				serverIssues.value = next.server
				carriedWarnings.value = next.carried
				if (warned.length) openIssues()
			}
			const warnText = launchWarningsText(warned)
			if (warnText) message.warning(warnText)
			// Another run was opened (or the canvas cleared) while this launch was in flight: it runs, but it never
			// takes over the view on screen.
			if (viewSeq !== runViewSeq) {
				message.info(`Run ${res.data.run_id} started; open it from Recent runs`)
				return
			}
			supersededLaunch = null
			runId.value = res.data.run_id
			pollRun(res.data.run_id)
		} catch (err: unknown) {
			// Refused (for its graph or anything else): nothing ran, so the run view goes back to what it was,
			// unless another run was opened meanwhile (that one stays).
			if (viewSeq === runViewSeq) {
				supersededLaunch = null
				restoreRunView()
			}
			message.error(apiErrorText(err, "Couldn't launch the response"))
			const found = issuesFromError(err)
			if (found && recordServer(seq, { source: "launch", issues: found, basis }, true)) openIssues()
		}

		function restoreRunView() {
			nodes.value = nodes.value.map(n =>
				n.data.result?.status === "pending" ? { ...n, data: { ...n.data, result: before.results.get(n.id) ?? null } } : n
			)
			runNodes.value = before.runNodes
			runStatus.value = before.runStatus
			runDry.value = before.runDry
			runAlertId.value = before.runAlertId
			runCustomer.value = before.runCustomer
			replayRunId.value = before.replayRunId
			replayFrom.value = before.replayFrom
			replayWiring.value = before.replayWiring
			running.value = before.running
			// The restored results keep their own receive times (received_at); the run's read time goes back too.
			lastPollAt.value = before.lastPollAt
			pollLost.value = before.pollLost
			// RB-28D: before the reads below, whose guard then leaves a gone run unread
			runUnavailable.value = before.unavailable
			if (before.polling && before.runId && runId.value === before.runId) pollRun(before.runId)
			else if (before.runId && runId.value === before.runId && waitingOnPerson(before.runStatus)) armWaitPoll(before.runId)
		}
	}

	// CF-D1: the context a launch sends, and a Validate too (so the server runs its Shuffle checks before Launch): the
	// customer, the alert launched from and the entity values filled in.
	function runContext(): { customer_code: string | null; alert_id: number | null; entities: Record<string, string> } {
		// RB-30: only the known entity names are sent, so nothing the Run inputs don't show can ever leave
		const cleaned: Record<string, string> = {}
		for (const { key } of ENTITY_TYPES) {
			const v = entities[key]
			if (typeof v === "string" && v.trim()) cleaned[key] = v.trim()
		}
		return { customer_code: customerCode.value || null, alert_id: launchedAlertId.value, entities: cleaned }
	}

	// The graph a launch (and a Validate) sends. The Start / End anchors and the dashed derived edges are a
	// canvas-only overlay: strip any virtual node or edge so the backend only ever sees real blocks.
	function runGraphPayload() {
		return stripVirtual({
			nodes: nodes.value.map(n => ({
				id: n.id,
				type: n.data.def.type,
				// SH10: an "any tool" block's blank value is left out (its presence asks the backend to map a value)
				inputs: stripBlankValueArg(n.data.def.type, n.data.bindings),
				foreach: n.data.foreach || null,
				name: n.data.name,
				notes: n.data.notes || undefined
			})),
			// Only {source,target,branch} — brandEdge's canvas fields (type/sourceHandle/markerEnd/data) never leave.
			edges: edges.value.map(edgePayload)
		})
	}

	// D22: ask the server for every structural issue (read-only: no run, no audit row), then ring the blocks
	// and open the issues panel. A clean answer says so in the panel and a toast.
	function validateNow() {
		return validateWith(runContext())
	}
	// SB-27D: the same check sent with a given context (validateNow sends runContext(); a use-case template loaded for a
	// customer the Run inputs don't name yet sends that customer, so its category issues show at once). `force` sends it
	// even while another Validate is in flight: a newly loaded canvas is checked at once, and the older answer (its
	// token moved with the load) is dropped. `validating` stays on until every check sent has answered.
	async function validateWith(context: PlaybookRunContext, force = false) {
		if (!nodes.value.length || (validating.value && !force)) return
		leaveApps()
		// RB-31: the answer holds for the context it was sent with (a use-case template's customer may not be the Run
		// inputs'), never for the one shown: a Shuffle check for another customer can't vouch for this launch
		const basis = issueBasis(nodes.value, edges.value, contextKey(context.customer_code ?? null, context.alert_id ?? null))
		const seq = ++issueSeq
		validatesInFlight++
		validating.value = true
		// Open the panel at once, so its "Checking" status shows while the server answers.
		openIssues()
		try {
			const res = await Api.playbooks.validateGraph(runGraphPayload(), context)
			const list = parseServerIssues(res.data?.issues)
			if (!recordServer(seq, { source: "validate", issues: list, basis })) return
			openIssues()
			// The toast tells what the ONE merged list says, never the server's half alone.
			const n = issueCount.value
			const elsewhere = issueCheckedElsewhere.value
			if (elsewhere) message.warning(elsewhere)
			else if (n === 0 && issueCheckPartial.value) message.info("No issues in this graph; sub-playbooks are checked at launch")
			else if (n === 0) message.success("No issues found")
			else if (!list.length) message.warning(`The server found no structural issues; ${n} issue${n === 1 ? "" : "s"} still to fix`)
			else if (res.data?.valid === false && !list.some(i => i.severity === "error")) message.warning(res.data.message)
		} catch (err: unknown) {
			if (seq === issueSeq) message.error(apiErrorText(err, "Couldn't validate the playbook"))
		} finally {
			validatesInFlight = Math.max(0, validatesInFlight - 1)
			validating.value = validatesInFlight > 0
		}
	}

	// SB-8D: re-runs /validate after a Shuffle credential re-check, quietly: it never leaves the Apps page, opens the
	// issues panel or toasts (the re-check's own status line says what happened). A background check yields to the
	// analyst's own actions: it never takes the sequence token (so a Save, Launch or Validate in flight keeps its
	// answer, its in-use dialog and its toasts), it isn't sent while a Validate runs, and its answer is dropped when a
	// newer action started (the token moved) or any other answer was recorded meanwhile. A failure keeps the issues listed.
	async function revalidate() {
		if (!nodes.value.length || validating.value) return
		const basis = currentBasis()
		const seq = issueSeq
		const before = serverIssues.value
		try {
			const res = await Api.playbooks.validateGraph(runGraphPayload(), runContext())
			if (serverIssues.value !== before) return
			recordServer(seq, { source: "validate", issues: parseServerIssues(res.data?.issues), basis })
		} catch {
			// the issues listed stay as they were
		}
	}

	onBeforeUnmount(stopPolling)

	// CF-D1: a hidden tab reads nothing; back in view, a run still waiting on a person is read at once (then slowly again).
	function onRunVisibility() {
		if (!pageVisible()) {
			clearWaitTimer()
			return
		}
		const rid = runId.value
		if (rid && !pollActive && !waitTimer && !deciding.value && waitingOnPerson(runStatus.value)) pollRun(rid)
	}
	if (typeof document !== "undefined") document.addEventListener("visibilitychange", onRunVisibility)
	onBeforeUnmount(() => {
		if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onRunVisibility)
	})

	// CF-5: record on the current run who posted its summary (from the post's answer, or a 409 that names it), so
	// the button reads "Summary posted by X at T" at once. Only for the run still shown: a reply that lands after
	// another run was opened changes nothing.
	function markSummaryPosted(rid: string, posted: PlaybookSummaryPosted | null | undefined) {
		const st = runStatus.value
		if (!posted || runId.value !== rid || !st || st.run_id !== rid) return
		runStatus.value = { ...st, summary_posted: posted }
	}

	// The summary a refused post names (409 summary_already_posted carries who posted it), or null.
	function refusedSummaryPosted(err: unknown): PlaybookSummaryPosted | null {
		if (typeof err !== "object" || err === null || !("response" in err)) return null
		const data: unknown = (err as { response?: { data?: unknown } }).response?.data
		if (typeof data !== "object" || data === null || !("summary_posted" in data)) return null
		const posted: unknown = (data as { summary_posted?: unknown }).summary_posted
		if (typeof posted !== "object" || posted === null) return null
		const by: unknown = (posted as { by?: unknown }).by
		const at: unknown = (posted as { at?: unknown }).at
		if (typeof by !== "string") return null
		return { by, at: typeof at === "string" ? at : null }
	}

	// Collate the run's results into one comment on the run's own alert (after the confirmation below).
	async function submitSummary() {
		const rid = runId.value
		if (!rid) return
		postingSummary.value = true
		try {
			const res = await Api.playbooks.postSummary(rid)
			// CF-5: the server records the post on the run (one per run); show it now rather than at the next read.
			markSummaryPosted(rid, res.data.summary_posted)
			message.success(res.data.message || "Summary posted to the alert")
		} catch (err: any) {
			// The 409s (not final yet / already posted) arrive as fixed text; an "already posted" names who posted it.
			markSummaryPosted(rid, refusedSummaryPosted(err))
			message.error(apiErrorText(err, "Couldn't post the summary"))
		} finally {
			postingSummary.value = false
		}
	}

	// Alert comments are visible to the customer in their portal, so posting the summary is confirmed first,
	// naming the run's own alert and customer.
	function postSummary() {
		// RB-28D: never for a run the analyst may no longer view (its button is hidden; a folded menu entry may linger)
		if (runUnavailableNotice.value) return
		confirmSummaryPost(dialog, summaryState.value, submitSummary)
	}

	// --- approve / deny / withdraw a pending change action (D27, D28, D29) -------
	// R12: every decision answers at once (an approved action then runs in the background), so the answer is
	// painted on the canvas AND the run view, and the run is polled until it settles. A decision first fences
	// the poller (a poll read before it never paints over its answer), and only one decision is in flight.
	const criticalConfirmShow = computed({
		get: () => criticalConfirm.value !== null,
		set: v => {
			if (!v) criticalConfirm.value = null
		}
	})
	const criticalMatches = computed(() => !!criticalConfirm.value && hostnameConfirmed(criticalTyped.value, criticalConfirm.value.host))
	function nodeHost(nodeId: string): string {
		// D24: an inner block of a sub-playbook is a run row, not a canvas block: read the run's rows first.
		const raw = runNodes.value.find(r => r.node_id === nodeId)?.data ?? nodes.value.find(x => x.id === nodeId)?.data.result?.data
		const d = raw as Record<string, unknown> | undefined
		const pi = d && typeof d === "object" ? (d.pending_inputs as Record<string, unknown> | undefined) : undefined
		return String((pi && pi.hostname) || "")
	}
	function confirmCritical() {
		const c = criticalConfirm.value
		if (!c || !criticalMatches.value) return
		const typed = serverStrip(criticalTyped.value)
		criticalConfirm.value = null
		if (c.resend) c.resend(typed)
		else approveNode(c.attempt.nodeId, { ...c.attempt, confirmHostname: typed })
	}

	// One decision at a time: a click while another is being sent is told so (never dropped silently).
	function busyDeciding(): boolean {
		if (!deciding.value) return false
		message.info("Another decision is still being sent; try again when it finishes")
		return true
	}

	// Stop the poller for a decision; whether one was armed (a refusal restarts it).
	function fence(): boolean {
		const wasActive = pollActive || running.value
		stopPolling()
		return wasActive
	}
	// A decision's answer: paint it (unless another run is on screen now), then poll the run until it settles.
	function afterDecision(rid: string, st: PlaybookRunStatusResponse): boolean {
		if (runId.value !== rid) return false
		paintRun(st)
		running.value = pollVerdict(st, 0) === "poll"
		pollRun(rid, { delay: FOLLOW_UP_POLL_MS, settleFloor: DECISION_SETTLE_POLLS })
		return true
	}
	// A refused decision decides nothing: the run is read again (a GET, never the decision) when it was being
	// polled, or when the refusal says it moved on (a 409).
	// CF-D1: a run that still waits on a person and wasn't read again gets its slow read back (the fence cleared it),
	// so a refused or abandoned decision (a prompt dismissed, a notice) never ends it.
	function afterRefusal(rid: string, wasActive: boolean, refresh: boolean) {
		if (runId.value !== rid) return
		if (refresh || wasActive) pollRun(rid)
		else if (waitingOnPerson(runStatus.value)) armWaitPoll(rid)
	}

	/**
	 * Approve an awaiting change action. `prior` carries what an earlier refusal of the SAME attempt asked for (a
	 * self-approval, the re-typed host, a drift acknowledgement with its fingerprint), so each prompt is asked
	 * once. A refusal is never re-sent by itself: only "Acknowledge and approve" re-sends one (acknowledgeDrift).
	 */
	async function approveNode(nodeId: string, prior: Partial<ApprovalAttempt> = {}) {
		const rid = runId.value
		if (!rid || busyDeciding()) return
		if (prior.runId && prior.runId !== rid) {
			message.warning("That approval was for another run; open it to decide")
			return
		}
		const attempt: ApprovalAttempt = {
			runId: rid,
			nodeId,
			selfApprove: !!prior.selfApprove,
			confirmHostname: prior.confirmHostname,
			acknowledgeDrift: !!prior.acknowledgeDrift,
			driftFingerprint: prior.driftFingerprint
		}
		setNotice(nodeId, null)
		deciding.value = { nodeId, kind: "approve" }
		const wasActive = fence()
		try {
			const res = await Api.playbooks.approveNode(rid, nodeId, {
				selfApprove: attempt.selfApprove,
				confirmHostname: attempt.confirmHostname,
				acknowledgeDrift: attempt.acknowledgeDrift,
				driftFingerprint: attempt.driftFingerprint
			})
			if (afterDecision(rid, res.data)) message.success("Approved — the action is running")
		} catch (err: unknown) {
			if (runId.value !== rid) return
			const r = readApproveRefusal(err)
			const next = classifyApproveRefusal(r, attempt)
			if (next.kind === "self-approve") {
				// Section 1.2 separation of duties: the launcher confirms before self-approving their own change.
				confirmSelfApprove(dialog, () => approveNode(nodeId, { ...attempt, selfApprove: true }))
			} else if (next.kind === "critical") {
				// Section 1.2 critical-asset protection: the approver re-types the hostname.
				criticalConfirm.value = { attempt, host: nodeHost(nodeId) }
				criticalTyped.value = ""
			} else if (next.kind === "notice") {
				setNotice(nodeId, next.notice)
			} else {
				message.error(next.message || "Couldn't approve the action")
			}
			// SBD-1: a Shuffle refusal keeps the block waiting; the run is read again so the card shows it still awaiting
			const shuffleWait = next.kind === "notice" && next.notice.kind === "wait" && isShuffleWaitCode(next.notice.code)
			// RB-28D: a 404 may mean the run is no longer the caller's to see: one read confirms it (only that read's 404 shows the notice)
			afterRefusal(rid, wasActive, (next.kind === "error" && (r.status === 409 || r.status === 404)) || shuffleWait)
		} finally {
			deciding.value = null
		}
	}

	// "Acknowledge and approve" on a drift notice: the one re-send, with the fingerprint the refusal returned
	// (a stale acknowledgement can't approve a diff the approver never saw).
	function acknowledgeDrift(nodeId: string) {
		const n = approvalNotices.value.get(nodeId)
		if (!n || n.kind !== "drift" || !n.rows.length || !n.fingerprint || !FINGERPRINT_RE.test(n.fingerprint)) return
		if (n.attempt.runId !== runId.value) return
		approveNode(nodeId, { ...n.attempt, acknowledgeDrift: true, driftFingerprint: n.fingerprint })
	}

	// Deny, withdraw and a prompt answer share one path: fence, POST, paint and poll, or say why it was refused.
	async function decideOther(
		nodeId: string,
		kind: Exclude<DecisionKind, "approve">,
		call: (rid: string) => Promise<{ data: PlaybookRunStatusResponse }>,
		done: (st: PlaybookRunStatusResponse) => void,
		fallback: string,
		option?: string,
		/** RB-6: a refusal the caller shows itself (true: no toast); the run is read again either way. */
		onRefused?: (err: unknown) => boolean
	) {
		const rid = runId.value
		if (!rid || busyDeciding()) return
		deciding.value = { nodeId, kind, option }
		const wasActive = fence()
		try {
			const res = await call(rid)
			if (afterDecision(rid, res.data)) done(res.data)
		} catch (err: unknown) {
			if (runId.value !== rid) return
			const status = readApproveRefusal(err).status
			// every refusal reads the server's `message` first (apiErrorText), unless the caller shows it on its card
			const handled = onRefused?.(err) === true
			if (!handled) message.error(apiErrorText(err, fallback))
			// RB-28D: a 404 is confirmed by one read of the run (a gone run then shows its notice at once). RB-29D: so is a
			// 503: a prompt answer that "may not have been saved" left its row running, and the re-read drops its card at
			// once rather than leaving options the server would refuse; one that wasn't saved stays awaiting, notice kept
			afterRefusal(rid, wasActive, status === 409 || status === 404 || status === 503)
		} finally {
			deciding.value = null
		}
	}
	// RB-10D: the reason (already cleaned by the confirm) goes only when there is one; a direct call sends none.
	async function denyNode(nodeId: string, reason?: string | null) {
		await decideOther(
			nodeId,
			"deny",
			rid => (reason ? Api.playbooks.denyNode(rid, nodeId, reason) : Api.playbooks.denyNode(rid, nodeId)),
			() => message.info("Action denied"),
			"Couldn't deny the action"
		)
	}
	// D28: the launcher withdraws their own change still awaiting approval; it never runs and its downstream skips.
	async function withdrawNode(nodeId: string, reason?: string | null) {
		await decideOther(
			nodeId,
			"withdraw",
			rid => (reason ? Api.playbooks.withdrawNode(rid, nodeId, reason) : Api.playbooks.withdrawNode(rid, nodeId)),
			() => message.success("Action withdrawn — it will not run"),
			"Couldn't withdraw the action"
		)
	}
	// D29: an approval past its deadline is settled 'expired' by the server when the run is read: read it once.
	function onApprovalExpired(nodeId: string, deadlineMs: number) {
		const rid = runId.value
		if (!rid) return
		const key = `${rid}|${nodeId}|${Math.round(deadlineMs / 60_000)}`
		if (expiryRefreshed.has(key)) return
		expiryRefreshed.add(key)
		if (!pollActive) pollRun(rid, { delay: 1000 })
	}
	// "Refresh" after the poller gave up: read the open run again (a GET, never a decision).
	function refreshRun() {
		const rid = runId.value
		// RB-28D: a run the caller may no longer view is never read again (nor its Refresh left spinning)
		if (!rid || runUnavailable.value?.runId === rid) return
		pollLost.value = false
		pollRun(rid)
		// After pollRun (whose stopPolling clears it): spins until the read answers or gives up.
		waitRefreshing.value = true
	}
	function approvalNotice(nodeId: string): ApprovalNotice | null {
		return approvalNotices.value.get(nodeId) ?? null
	}
	// D38: the approvals queue (every approval the caller may decide, across runs): one list and one poll shared by
	// the top bar's badge and the Approvals view. Its critical-asset prompt is this page's modal.
	const approvalsQueue = useApprovalsQueue({
		message,
		dialog,
		typeLabels,
		viewShown: approvalsView,
		openRunId: runId,
		refreshOpenRun: () => refreshRun(),
		askCritical: (attempt, host, resend) => {
			criticalConfirm.value = { attempt, host, resend }
			criticalTyped.value = ""
		},
		decisionReasonMax: cat.decisionReasonMax
	})
	// RB-28D: the open run went (its read answered 404): the server no longer lists its decisions for this analyst, so
	// each list already read is read again (a GET, never a decision).
	onRunGone = () => {
		for (const scope of ["decidable", "mine"] as const) {
			if (approvalsQueue.lists[scope].loaded) void approvalsQueue.refresh(scope)
		}
	}

	/**
	 * RB-10D: the open run's awaiting block as an approvals-queue item (its run row first, as nodeHost reads it, else the
	 * canvas block's result), so the run page confirms exactly as the queue does. Null when the block isn't in the run.
	 */
	function decisionItem(nodeId: string): PlaybookApprovalItem | null {
		const rid = runId.value
		if (!rid) return null
		const row = runNodes.value.find(r => r.node_id === nodeId) ?? nodes.value.find(x => x.id === nodeId)?.data.result
		if (!row) return null
		return runApprovalItem(row, runStatus.value, rid, authStore.userName)
	}

	/**
	 * RB-10D: a decision from the run page asks first, as the approvals queue does. Approve names the action, target and
	 * customer (and says when it is a self-approval), then a recorded critical asset asks for its hostname before
	 * anything is sent; Deny and Withdraw name the same and take an optional reason. Nothing is ever sent unconfirmed.
	 */
	function confirmDecision(nodeId: string, kind: "approve" | "deny" | "withdraw") {
		const rid = runId.value
		if (!rid || busyDeciding()) return
		const item = decisionItem(nodeId)
		if (!item) {
			message.error("This action is no longer in the run; refresh it")
			return
		}
		if (kind === "approve") {
			const c = approveConfirm(item, typeLabels.value)
			dialog.warning({
				title: c.title,
				content: () => h("div", { class: "rb-queue-confirm", style: "white-space: pre-wrap; overflow-wrap: anywhere" }, c.content),
				positiveText: c.positiveText,
				negativeText: c.negativeText,
				onPositiveClick: () => {
					const attempt: ApprovalAttempt = { runId: rid, nodeId, selfApprove: item.self_requested }
					const host = criticalHost(item)
					if (hostTarget(item)?.critical && host) {
						criticalConfirm.value = { attempt: { ...attempt, acknowledgeDrift: false }, host }
						criticalTyped.value = ""
						return
					}
					void approveNode(nodeId, attempt)
				}
			})
			return
		}
		askDecisionReason(dialog, {
			kind,
			item,
			typeLabels: typeLabels.value,
			max: cat.decisionReasonMax.value,
			onConfirm: reason => {
				void (kind === "deny" ? denyNode(nodeId, reason) : withdrawNode(nodeId, reason))
			}
		})
	}
	// --- prompt: answer an analyst question mid-flow (SOAR Prompt block) ---------
	function promptQuestion(node: FlowNode): string {
		return promptQuestionOf(node.data.result)
	}
	function promptOptions(node: FlowNode): string[] {
		return promptOptionsOf(node.data.result)
	}
	async function respondPrompt(nodeId: string, option: string) {
		await decideOther(
			nodeId,
			"respond",
			rid => {
				// RB-29D: answering again clears the last "wasn't saved" notice (a new refusal sets its own)
				if (approvalNotice(nodeId)?.kind === "unsaved") setNotice(nodeId, null)
				return Api.playbooks.respondNode(rid, nodeId, option)
			},
			() => message.success(`Answered: ${visibleText(option)}`),
			"Couldn't submit the answer",
			option,
			// RB-6: an answer refused because the endpoint mode changed since launch is kept on the prompt's card (its
			// options disabled, the server's text), as an approval card keeps it, with no toast. RB-29D: an answer the server
			// couldn't save (503) is kept on the card too, its options enabled to answer again, and still toasted with the
			// server's message (a "may not have been saved" row moves on, and the toast keeps its advice). Anything else: a toast
			err => {
				const n = promptRefusalNotice(err)
				if (!n) return false
				setNotice(nodeId, n)
				return n.kind === "closed"
			}
		)
	}

	// --- D33/D34: cancel, resume and settle (R17, R18) ---------------------------
	// Each is offered only when the server says so (`can_cancel`, `can_resume`, `can_settle` + `settle_outcomes`), sent
	// through decideOther (one action at a time, the answer painted at once, then polled; a refusal reads the server's
	// `{message}` and a 409 re-reads the run), and never retried by itself. A confirmation is pinned to the run it was
	// opened for: confirmed after another run was opened, it sends nothing.
	/** A run block's label, inner sub-playbook blocks included, for confirmations and the interrupted-run banner. */
	function runBlockLabel(id: string): string {
		const row = runNodes.value.find(r => r.node_id === id)
		if (row) return logRowLabel(row, runLabels.value, typeLabels.value)
		return own(runLabels.value, id) ?? id
	}
	/** Whether the server says the signed-in analyst may cancel the open run (R17 `can_cancel`). */
	// RB-28D: never for a run the caller may no longer view
	const canCancelRun = computed(
		() => !!runStatus.value && runStatus.value.run_id === runId.value && runStatus.value.can_cancel === true && !runUnavailableNotice.value
	)
	async function sendCancel(rid: string) {
		if (runId.value !== rid) {
			message.warning("Another run is open now; nothing was cancelled")
			return
		}
		await decideOther(
			"",
			"cancel",
			r => Api.playbooks.cancelRun(r),
			st => {
				message.success(cancelledToast(inFlight(st)))
				loadHistory()
			},
			"Couldn't cancel the run"
		)
	}
	function cancelRun() {
		const rid = runId.value
		const st = runStatus.value
		if (!rid || !st || !canCancelRun.value || busyDeciding()) return
		dialog.warning({
			...cancelConfirm(cancelPreview(st, riskOfType)),
			onPositiveClick: () => {
				sendCancel(rid)
			}
		})
	}
	/** Resume an interrupted run (R18), only when the server offers it. No confirmation: a resume never repeats a write. */
	async function resumeRun() {
		const st = runStatus.value
		if (!st || st.run_id !== runId.value || st.can_resume !== true) return
		await decideOther(
			"",
			"resume",
			r => Api.playbooks.resumeRun(r),
			a => {
				message.success(a.message || "Run resumed")
				loadHistory()
			},
			"Couldn't resume the run"
		)
	}
	async function sendSettle(rid: string, nodeId: string, outcome: PlaybookSettleOutcome) {
		if (runId.value !== rid) {
			message.warning("Another run is open now; nothing was settled")
			return
		}
		await decideOther(
			nodeId,
			"settle",
			r => Api.playbooks.settleNode(r, nodeId, outcome),
			a => {
				message.success(a.message || "Block settled")
				loadHistory()
			},
			"Couldn't settle the block",
			outcome
		)
	}
	// D34: an interrupted run whose Re-run or Resume waits for a host's change lock (`waiting_for_lock`, a block's
	// `lock_held_until`) is read once more just after the earliest expiry, so the button the card promises appears by
	// itself (as D29 reads an approval once at its deadline). One timer; each (run, expiry) is read once, never in a loop.
	let lockTimer: ReturnType<typeof setTimeout> | null = null
	const lockRefreshed = new Set<string>()
	// setTimeout's longest delay (about 24.8 days); a later expiry is read when the run is next opened or checked.
	const MAX_TIMER_MS = 2_147_483_647
	function clearLockTimer() {
		if (lockTimer) {
			clearTimeout(lockTimer)
			lockTimer = null
		}
	}
	watch(runStatus, st => {
		clearLockTimer()
		const rid = runId.value
		if (!st || !rid || st.run_id !== rid) return
		const expiry = nextLockExpiry(st)
		if (expiry === null) return
		const key = `${rid}|${expiry}`
		if (lockRefreshed.has(key)) return
		const wait = Math.max(expiry - Date.now(), 0) + 1000
		if (wait > MAX_TIMER_MS) return
		lockTimer = setTimeout(() => {
			lockTimer = null
			lockRefreshed.add(key)
			if (runId.value !== rid || pollActive || deciding.value) return
			pollRun(rid)
		}, wait)
	})
	onBeforeUnmount(clearLockTimer)
	/**
	 * The interrupted-run banner's block buttons: select the block AND show the pane its Re-run / Skip (or approval /
	 * prompt) card is in, back in the Editor first, whatever the layout (an overlay rail, a collapsed pane, the Apps page).
	 */
	function selectRecoveryBlock(id: string) {
		leaveApps()
		selectLogBlock(id)
		const r = runNodes.value.find(x => x.node_id === id)
		// SB-3: an error block offered the check in Shuffle carries its card in the same pane.
		const checkable = r?.status === "error" && r.can_check_shuffle === true
		if (r && (r.status === "interrupted" || r.status === "awaiting_approval" || r.status === "awaiting_prompt" || checkable)) {
			mode.value = "run"
			ws.reveal("left")
		}
	}
	/** Re-run or skip an interrupted block (R18), behind a confirmation; only an outcome the server offers this caller. */
	function settleBlock(nodeId: string, outcome: PlaybookSettleOutcome) {
		const rid = runId.value
		if (!rid) return
		const row = runNodes.value.find(r => r.node_id === nodeId)
		if (!row || row.status !== "interrupted" || row.can_settle !== true) return
		if (!Array.isArray(row.settle_outcomes) || !row.settle_outcomes.includes(outcome)) return
		if (busyDeciding()) return
		dialog.warning({
			...settleConfirm({
				outcome,
				kind: recoveryKind(riskOfType(row.node_type)),
				label: runBlockLabel(nodeId),
				dryRun: runDry.value,
				runInterrupted: runStatus.value?.status === "interrupted",
				// SB-15: its Shuffle run is parked at a User Input step and can still go on there
				waiting: isShuffleWaiting(row.status, row.data)
			}),
			onPositiveClick: () => {
				sendSettle(rid, nodeId, outcome)
			}
		})
	}

	// SB-3: the note a check's answer leaves on its block, stamped with the block as it was read, so it disappears once
	// the block moves on (another status or attempt) or another run is open.
	function setCheckNote(nodeId: string, note: ShuffleCheckNote | null) {
		const next = new Map(shuffleCheckNotes.value)
		if (note) next.set(nodeId, note)
		else next.delete(nodeId)
		shuffleCheckNotes.value = next
	}
	function stampCheckNote(rid: string, nodeId: string, text: string, tone: ShuffleCheckNote["tone"]) {
		const row = runNodes.value.find(r => r.node_id === nodeId)
		if (!row) return
		setCheckNote(nodeId, {
			runId: rid,
			status: row.status,
			attempt: row.attempt ?? 0,
			error: typeof row.error === "string" ? row.error : "",
			settled: shuffleOutcomeRecord(row.data) !== null,
			text,
			tone
		})
	}
	/** SB-3: the answer of the last check in Shuffle of this block, while the block is still as it was then; else null. */
	function shuffleCheckNote(nodeId: string): ShuffleCheckNote | null {
		const note = shuffleCheckNotes.value.get(nodeId)
		if (!note || note.runId !== runId.value) return null
		const row = runNodes.value.find(r => r.node_id === nodeId)
		if (!row || row.status !== note.status || (row.attempt ?? 0) !== note.attempt) return null
		// A block settled from Shuffle's record (by this check, another tab or someone else) has its answer in its
		// result view; a note left from before, or a refusal that found it settled, would offer a card it no longer has.
		const settled = shuffleOutcomeRecord(row.data) !== null
		if (settled || note.settled) return null
		if ((typeof row.error === "string" ? row.error : "") !== note.error) return null
		return note
	}
	/**
	 * SB-3: check a Shuffle block that may have run in Shuffle: one read of Shuffle's own record, only when the server
	 * offers it to this caller (`can_check_shuffle`). Nothing runs again, so no confirmation. A settled answer (`ok` or
	 * `failed`) is painted and the run is polled until it settles; "Shuffle can't tell yet" leaves the block as it was
	 * (the button stays) and the earlier poll state back; a refusal shows the server's own text (a shared org's calmly).
	 */
	async function checkShuffle(nodeId: string) {
		const rid = runId.value
		if (!rid) return
		const row = runNodes.value.find(r => r.node_id === nodeId)
		if (!row || row.can_check_shuffle !== true) return
		if (busyDeciding()) return
		setCheckNote(nodeId, null)
		deciding.value = { nodeId, kind: "shuffle_check" }
		const wasActive = fence()
		try {
			const res = await Api.playbooks.checkShuffleOutcome(rid, nodeId)
			if (runId.value !== rid) return
			const text = (typeof res.data.message === "string" && res.data.message.trim()) || CANT_TELL_YET
			const decision = res.data.shuffle_outcome
			if (decision === "ok" || decision === "failed") {
				// The block moved on (ok, or an error whose failure path runs): the toast and its result view's
				// "Settled from Shuffle's record" carry the answer; the card is gone with the check it offered.
				if (afterDecision(rid, res.data)) {
					// A failure is no success: its failure path runs (or the run stops), so it reads as a warning.
					if (decision === "ok") message.success(text)
					else message.warning(text)
					loadHistory()
				}
			} else {
				paintRun(res.data)
				stampCheckNote(rid, nodeId, text, "info")
				message.info(text)
				afterRefusal(rid, wasActive, false)
			}
		} catch (err: unknown) {
			if (runId.value !== rid) return
			const shared = sharedOrgRefusal(err)
			const status = readApproveRefusal(err).status
			const text = shared ?? apiErrorText(err, "Couldn't check this block in Shuffle")
			// SB-14D: Shuffle couldn't confirm the org's sub-organizations (a 502 in its fixed words): retryable, a
			// warning rather than an error
			const tone: ShuffleCheckNote["tone"] = shared ? "info" : status === 409 || isOrgUnconfirmed(text) ? "warning" : "error"
			stampCheckNote(rid, nodeId, text, tone)
			message[tone](text)
			afterRefusal(rid, wasActive, status === 409 || status === 404)
		} finally {
			deciding.value = null
		}
	}

	// --- saved-playbook library (its open flag is declared with the views, above) ---
	// The drawer, the sub-playbook picker and the Playbooks app read the catalogue's one library answer.
	const libraryLoading = computed(() => cat.isLoading("library"))
	const savedPlaybooks = computed(() => cat.savedPlaybooks.value)
	const templates = computed(() => cat.templates.value)
	// Playbook names by id, for the sub-playbook block's card and its auto name / subtitle.
	const playbookNames = computed<Record<string, string>>(() =>
		Object.fromEntries([...templates.value, ...savedPlaybooks.value].map(p => [p.id, p.name]))
	)

	// --- block names (D09): every block gets a unique name (`virustotal_reputation_1`), shown everywhere
	// and sent with the run and the saved graph. The engine still runs on ids, so a rename breaks no binding.
	// Defined here (after playbookNames) so an auto name can slug a sub-playbook by its playbook; called from
	// the add/duplicate/select paths above as hoisted function declarations.
	const nameOpts = () => ({ playbookNames: playbookNames.value })
	/** The names already used, lowercased, excluding one block (so its own name doesn't block a rename). */
	function nameTaken(exceptId?: string): Set<string> {
		return namesTaken(nodes.value, exceptId)
	}
	/** A fresh, unique auto name for a block from its slug and the names already taken. */
	function autoNameOf(node: FlowNode): string {
		return autoNameFor(node, nodes.value, nameOpts())
	}
	/** Name every block that has no valid name yet, incrementally (never renumbering the named ones). */
	function ensureNames() {
		for (const node of nodes.value) {
			if (!isBlockName(node.data.name)) {
				node.data.name = autoNameOf(node)
				node.data.nameCustom = false
			}
		}
	}
	/** Re-slug a block's auto name after its action/artifact/playbook/shell changes — unless renamed by hand. */
	function refreshAutoName(node: FlowNode) {
		reslugAutoName(node, nodes.value, nameOpts())
	}
	/** A block's display name by id (for bindings, for-each, branches, the timeline): its name, else its id. */
	function blockRef(id: string): string {
		return own(nodeLabels.value, id) ?? id
	}

	// --- D12: auto-arrange, flow direction, data links and Go to block ---------------------------------
	/** Every block as { id, name } for the "Go to block" search; the same labels the cards and timeline use. */
	const blockList = computed(() => nodes.value.map(n => ({ id: n.id, name: blockRef(n.id) })))
	/** The nodes/edges in the shape layout.arrange reads (its dependency fields only). */
	function layoutGraph() {
		return {
			nodes: nodes.value.map(n => ({ id: n.id, data: { bindings: n.data.bindings, foreach: n.data.foreach ?? null } })),
			edges: edges.value.map(e => ({ source: e.source, target: e.target }))
		}
	}
	const reducedMotion = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
	// Lay the whole canvas out from the engine's run order (layout.ts). Called from the toolbar, a direction
	// change, and on loading a template / opening a run — never silently on a saved playbook with positions.
	function autoArrange() {
		if (!nodes.value.length) return
		const g = layoutGraph()
		const { positions } = arrange(g.nodes, g.edges, { direction: layoutDirection.value, sizes: measuredSizes() })
		nodes.value = nodes.value.map(n => {
			const p = own(positions, n.id)
			return p ? { ...n, position: { x: p.x, y: p.y } } : n
		})
		relayoutTerminals()
		if (!reducedMotion()) {
			animating.value = true
			setTimeout(() => (animating.value = false), 220)
		}
		scheduleFit()
	}
	// Switch the flow direction: move the handles (so Vue Flow re-routes the edges) and re-arrange. This is an
	// explicit user action, so it re-lays a saved playbook's cards too — author positions are kept only while
	// the direction is unchanged.
	function setDirection(d: LayoutDirection) {
		if (layoutDirection.value === d) return
		layoutDirection.value = d
		relayoutTerminals()
		// once the cards and terminals have rendered their handles on the new sides (before that, the old ones are read)
		nextTick(() => flow?.updateNodeInternals?.())
		autoArrange()
	}
	function toggleDataLinks() {
		dataLinksVisible.value = !dataLinksVisible.value
	}
	// Centre a block and pulse it (the "Go to block" search). Always centres (unlike revealBlock, which only
	// moves when the block is off-screen), since the analyst asked to go there.
	function goToBlock(id: string) {
		const node = nodes.value.find(n => n.id === id)
		if (!node) return
		selectedId.value = id
		pulseId.value = id
		setTimeout(() => {
			if (pulseId.value === id) pulseId.value = null
		}, 1200)
		if (!flow) return
		flow.setCenter(node.position.x + CARD_BOX.w / 2, node.position.y + CARD_BOX.h / 2, {
			zoom: flow.viewport.value.zoom,
			duration: reducedMotion() ? 0 : 200
		})
	}

	// D18 + D22: select and centre the block an issue names (back in the Editor first, when the Apps page is up).
	function selectIssueBlock(id: string) {
		leaveApps()
		goToBlock(id)
	}
	// Launch (not Dry run): when there are unresolved issues, confirm before launching; a clean playbook launches
	// straight away. The dry run stays unguarded (it executes nothing). RB-13: the Debugger's Run goes through here too.
	function launchGuarded() {
		// RB-31: the last check was for another customer or alert than this launch sends: validate for this one first
		const elsewhere = issueCheckedElsewhere.value
		if (elsewhere) {
			dialog.warning({
				title: "Checked for another customer or alert",
				content: elsewhere,
				positiveText: "Validate for this launch",
				negativeText: "Open run inputs",
				onPositiveClick: () => {
					validateNow()
				},
				onNegativeClick: () => {
					openRunInputs()
				}
			})
			return
		}
		// A live server error on an unchanged block is exactly what the launch gate refuses: say so, and
		// offer Validate / Review rather than a launch that is bound to come back refused.
		const serverErrors = issues.value.filter(i => i.kind === "server" && i.severity === "error").length
		if (serverErrors > 0) {
			dialog.warning({
				title: "The server will refuse this launch",
				content: `The last check found ${serverErrors} error${serverErrors === 1 ? "" : "s"} the launch gate refuses. Fix ${serverErrors === 1 ? "it" : "them"} (errors block a launch; warnings don't), then validate again. Once fixed, it launches for ${launchTargetText()}.`,
				positiveText: "Validate again",
				negativeText: "Review",
				onPositiveClick: () => {
					validateNow()
				},
				onNegativeClick: () => {
					openIssues()
				}
			})
			return
		}
		if (issueCount.value > 0) {
			const n = issueCount.value
			const { errors, warnings } = issueTally(issues.value)
			dialog.warning({
				title: "Launch with unresolved issues?",
				content: `This playbook has ${n} issue${n === 1 ? "" : "s"} to fix (${errors} error${errors === 1 ? "" : "s"}, ${warnings} warning${warnings === 1 ? "" : "s"}). It launches for ${launchTargetText()}. Launch it anyway?`,
				positiveText: "Launch anyway",
				negativeText: "Review",
				onPositiveClick: () => launch(false)
			})
			return
		}
		launch(false)
	}

	// Inputs of a pending change action that carry untrusted (fetched/endpoint) data, with the source block
	// each came from by name (D08's `untrusted_sources`, else the legacy id mapped through the names table)
	// — the backend flags these (§1.1) so the approver verifies before approving.
	function untrustedInputs(node: FlowNode) {
		return untrustedSourceRows(node.data.result?.data as Record<string, unknown> | undefined, nodeLabels.value)
	}

	// --- the inspector's Info editors (D09; D11 makes this a tab) -------------------------------------
	/** "" when `draft` is a valid, free name for the block; else the fixed inline refusal. */
	function blockNameError(node: FlowNode, draft: string): string {
		return validName(draft, nameTaken(node.id))
	}
	/** Rename a block by hand (only when valid and free), pinning it so it stops following the action. */
	function setBlockName(node: FlowNode, value: string) {
		renameBlock(node, value, nodes.value)
	}
	/** Drop a hand-picked name and go back to the auto name. */
	function useAutoName(node: FlowNode) {
		clearCustomName(node, nodes.value, nameOpts())
	}
	/** Set a block's notes, capped at the maximum. */
	function setBlockNotes(node: FlowNode, value: string) {
		node.data.notes = value.slice(0, BLOCK_NOTES_MAX) // rb-allow-slice: notes cap at 500
	}

	const saveName = ref("")
	const saving = ref(false)
	const librarySearch = ref("")
	// PB-1: every word typed is found in the name, the description, a tag or a tag's readable name (templateGroups.ts)
	function matchesLibrarySearch(p: PlaybookSummary): boolean {
		return templateMatches(p, librarySearch.value)
	}
	const filteredTemplates = computed(() => templates.value.filter(matchesLibrarySearch))
	const filteredSavedPlaybooks = computed(() => savedPlaybooks.value.filter(matchesLibrarySearch))

	// RB-18D: the Recent runs lists, paged by the server's cursor ("Load older"); a failed read says so (Retry) and keeps
	// the last good runs, never an empty "No runs yet."
	const runHistoryStore = useRunHistory()
	const history = runHistoryStore.runs

	async function loadHistory() {
		await runHistoryStore.load()
	}
	function loadOlderHistory() {
		return runHistoryStore.loadOlder()
	}

	async function openLibrary() {
		if (appsView.value || approvalsView.value) apps.showEditor()
		libraryOpen.value = true
		loadHistory()
		// a failed re-read keeps the last good list: the drawer (RB-31) and the Playbooks app say it couldn't refresh
		await cat.reload("library")
	}

	// Re-open a past run on the canvas (its nodes + results); a pending approval can be decided from here. When
	// the run recorded its graph (D08), the canvas is rebuilt with the run's real bindings, for-each, branches
	// and edges (D17); otherwise (a pre-D08 run) its blocks fall back to a bare grid, flagged "wiring not recorded".
	// RB-4: reopening a run replaces the canvas too, so a canvas with unsaved changes asks first.
	async function openRun(rid: string) {
		await confirmDiscard(
			{
				title: "Open this run?",
				content: "You have unsaved changes. Opening the run replaces the canvas and discards them.",
				positiveText: "Open"
			},
			() => doOpenRun(rid)
		)
	}
	// RB-14: whether the caller may view a run (a host_locked refusal's holder): the server's own rule, by reading its
	// status (404 for a run they may not see). A path-unsafe id is never asked about.
	async function runViewable(rid: string): Promise<boolean> {
		if (!HOLDER_RUN_RE.test(rid)) return false
		try {
			await Api.playbooks.runStatus(rid)
			return true
		} catch {
			return false
		}
	}
	async function doOpenRun(rid: string) {
		// RB-30: never rebuilt against an empty block library (every block would be missing): wait for it, or refuse
		// with the catalogue's error and leave the canvas (and a run still polled) as it is
		// D27: a newer reopen (or launch, or reset: Clear, New, Edit as new) wins; the current run keeps its poller until
		// this one answers. Both numbers are taken before the wait, so a Clear during it drops this reopen too.
		const cseq = ++canvasLoadSeq
		const seq = ++runViewSeq
		if (!(await blockLibraryReady(`run ${visibleText(rid)}`, () => openRun(rid)))) return
		if (seq !== runViewSeq || cseq !== canvasLoadSeq) return
		leaveApps()
		try {
			const res = await Api.playbooks.runStatus(rid)
			if (seq !== runViewSeq || cseq !== canvasLoadSeq) return
			stopPolling()
			supersededLaunch = null
			pollLost.value = false
			waitReadFailed.value = false
			// RB-28D: the run answered, so it is visible again (the same run reopened: watch(runId) doesn't fire)
			runUnavailable.value = null
			const st = res.data
			const at = Date.now()
			lastPollAt.value = at
			applyRunMeta(st)
			runStatus.value = st
			const stamped = shownRows(st, at)
			const resultsById: Record<string, PlaybookNodeRun> = {}
			for (const nr of stamped) resultsById[nr.node_id] = nr
			const graphNodes = st.graph?.nodes ?? []
			const authoredOf: Record<string, string | null> = {}
			const rebuilt: FlowNode[] = []
			// RB-30: the run's blocks this CoPilot can't draw (their type isn't offered), what read them, and the edges kept
			// (only those whose two ends are drawn: none dangles)
			const known = (t: string) => !!own(defByType.value, t)
			let dropped: DroppedBlock[] = []
			const detached: DetachedBlock[] = []
			let graphEdges: PlaybookGraphEdge[] = []
			// a recorded graph is the run's wiring even when none of its blocks can be drawn (an empty canvas, said so)
			const wiring = graphNodes.length > 0
			if (wiring) {
				// The recorded graph — rebuilt the EXACT way loadPlaybook rebuilds a saved graph (RB-15's split: a node
				// type no longer in the registry is left out and listed, never breaking the reopen).
				const split = splitLoadable(st.graph ?? {}, known)
				dropped = split.dropped
				graphEdges = split.edges
				const droppedIds = new Set(dropped.map(d => d.id))
				for (const gn of graphNodes) {
					const def = own(defByType.value, gn.type)
					if (!def) continue
					const authored = cleanName(gn.name)
					authoredOf[gn.id] = authored
					const kept = detachFromDropped(gn, droppedIds)
					if (kept.detached) detached.push(kept.detached)
					rebuilt.push({
						id: gn.id,
						type: "playbook",
						position: { x: 80, y: 60 },
						data: {
							def,
							bindings: { ...kept.inputs },
							result: own(resultsById, gn.id) ?? null,
							params: savedParams(gn.type, gn.inputs?.parameters),
							// CF-8: a for-each list is never optional on the canvas, so an imported one loses `optional` / `default` here
							foreach: gn.foreach && !kept.foreachDropped ? { node: gn.foreach.node, path: gn.foreach.path ?? undefined } : null,
							name: authored ?? undefined,
							nameCustom: !!authored,
							notes: cleanNotes(gn.notes)
						}
					})
				}
			} else {
				// No recorded graph (a pre-D08 run): a bare grid of the run's blocks, keeping today's behaviour.
				dropped = splitLoadable({ nodes: stamped.map(nr => ({ id: nr.node_id, type: nr.node_type, name: nr.name ?? null })) }, known).dropped
				stamped.forEach((nr, i) => {
					const def = own(defByType.value, nr.node_type)
					if (!def) return
					const authored = cleanName(nr.name)
					authoredOf[nr.node_id] = authored
					rebuilt.push({
						id: nr.node_id,
						type: "playbook",
						position: { x: 80 + (i % 3) * CARD_BOX.w, y: 60 + Math.floor(i / 3) * CARD_BOX.h },
						data: { def, bindings: {}, result: nr, params: {}, name: authored ?? undefined, nameCustom: !!authored }
					})
				})
			}
			// The reopened run echoes each block's name; fill any missing deterministically by position.
			const names = assignNames(rebuilt, nameOpts())
			for (const n of rebuilt) {
				n.data.name = own(names, n.id)
				n.data.nameCustom = nameCustomOnLoad(authoredOf[n.id] ?? null, own(names, n.id) ?? "")
			}
			// CF-D1 / R19: the flow direction the run was launched with (graph.meta.layout) applies to the canvas, as a
			// loaded playbook's does, without overwriting the viewer's own stored preference.
			const metaDir = st.graph?.meta?.layout?.direction
			if ((metaDir === "LR" || metaDir === "TB") && metaDir !== layoutDirection.value) {
				skipLayoutPersist = true
				layoutDirection.value = metaDir
			}
			// R19: the positions the run was launched from, used only when every rebuilt block has one (a sub-playbook's
			// inlined `sp/x` blocks never do): otherwise the whole graph is auto-arranged, as before.
			const launched = st.layout && typeof st.layout === "object" ? st.layout : {}
			const exact = new Map<string, { x: number; y: number }>()
			if (wiring) {
				for (const n of rebuilt) {
					const p = own(launched, n.id)
					if (p && typeof p.x === "number" && typeof p.y === "number" && Number.isFinite(p.x) && Number.isFinite(p.y)) {
						exact.set(n.id, { x: p.x, y: p.y })
					}
				}
			}
			if (wiring && exact.size === rebuilt.length) {
				for (const n of rebuilt) n.position = exact.get(n.id) ?? n.position
			} else if (wiring) {
				// Auto-arrange the rebuilt graph the same way a template load does (the run stored no positions, or not
				// for every block): the SAME arrange(D12) path, at the nominal card size since the cards are not on the canvas.
				const graph = {
					nodes: rebuilt.map(n => ({ id: n.id, data: { bindings: n.data.bindings, foreach: n.data.foreach ?? null } })),
					edges: graphEdges.map(e => ({ source: e.source, target: e.target }))
				}
				const { positions } = arrange(graph.nodes, graph.edges, { direction: layoutDirection.value })
				for (const n of rebuilt) n.position = own(positions, n.id) ?? n.position
			} else {
				// A bare grid: arrange only re-ranks it into a flow when something there does (>1 rank).
				const ranked = arrange(
					rebuilt.map(n => ({ id: n.id, data: { bindings: {}, foreach: null } })),
					[],
					{ direction: layoutDirection.value }
				)
				if (ranked.maxRank > 0) {
					for (const n of rebuilt) n.position = own(ranked.positions, n.id) ?? n.position
				}
			}
			// DE-2: the launch positions are kept exactly; once the cards are measured with their results, the
			// resolver pushes apart any that overlap, never as an edit (no dirty flag, no undo step).
			resetMeasurements()
			loadPass = "view"
			nodes.value = rebuilt
			relayoutTerminals()
			edges.value = graphEdges.map(e => brandEdge({ id: nanoid(6), source: e.source, target: e.target, branch: e.branch || undefined }))
			// RB-30: the run's alert, customer and entities become the builder's (so a node-bound input shows the value it
			// received), and a relaunch sends exactly them: never this run's host with another alert's id. What the Run
			// inputs show is what runContext() sends.
			const adopted = adoptRunContext(st)
			runId.value = rid
			runNodes.value = stamped
			approvalNotices.value = new Map()
			shuffleCheckNotes.value = new Map()
			replayRunId.value = rid
			replayFrom.value = st.created_at ?? null
			replayWiring.value = wiring
			selectedId.value = null
			resetIdentity("run")
			reopenedName = typeof st.playbook_name === "string" ? st.playbook_name : null
			// RB-30: the blocks left out stay listed (a reopened run has no stored identity, so a Save opens Save as)
			nextTick(() => markClean(dropped, detached))
			resetHistory()
			placement.setAddIndex(rebuilt.length)
			libraryOpen.value = false
			// Land in Run, on the reopened run and its log.
			mode.value = "run"
			dataTab.value = "debugger"
			ws.reveal("right")
			if (rebuilt.some(n => n.data.def.type === "velociraptor_collect")) loadCatalog()
			if (rebuilt.some(n => n.data.def.type === "copilot_action")) loadActions()
			if (rebuilt.some(n => n.data.def.type === "subplaybook")) loadPlaybookOptions()
			scheduleFit()
			// RB-30: never a plain "Opened run" over blocks left out: name each one, and where a waiting one is decided
			closeDroppedToast()
			if (dropped.length) {
				const waitingIds = new Set(stamped.filter(nr => nr.status === "awaiting_approval" || nr.status === "awaiting_prompt").map(nr => nr.node_id))
				const waiting = dropped.filter(d => waitingIds.has(d.id))
				droppedToast = message.warning(droppedRunToast(rid, dropped, { detached, waiting }), { duration: 0, closable: true }) ?? null
			} else {
				message.success(`Opened run ${rid}`)
			}
			announceRunTarget(adopted)
			// D27: a run still running stays live (polled until it settles); a finished one is shown as it is.
			const verdict = pollVerdict(st, 0)
			running.value = verdict === "poll"
			if (verdict !== "stop") pollRun(rid, { delay: FOLLOW_UP_POLL_MS })
			// CF-D1: a run waiting on a person is read again slowly, so a decision made elsewhere shows here.
			else if (waitingOnPerson(st)) armWaitPoll(rid)
		} catch (err: any) {
			if (seq !== runViewSeq || cseq !== canvasLoadSeq) return
			// A launch this reopen took over left its pending marks and nothing polling: put its earlier view back.
			if (supersededLaunch && !pollActive && running.value) {
				const s = supersededLaunch
				supersededLaunch = null
				s.restore()
			}
			message.error(err?.response?.data?.message || "Couldn't open the run")
		}
	}

	// "Edit as new playbook" from the Debugger: drop the replay framing and the run state, keep the blocks and
	// wiring on the canvas as a fresh, untitled playbook the analyst can change and save.
	function editAsNewPlaybook() {
		// RB-30: a canvas load still waiting never lands over the new playbook
		canvasLoadSeq++
		resetRunState()
		loadPass = null
		resetIdentity("new")
		selectedId.value = null
		// a new playbook is edited: Build (the reopened run was read in Run, on a read-only canvas)
		mode.value = "build"
		// RB-30: the reopened run's context (alert, customer, entities) stays the builder's, so a launch from here sends
		// it; and the run's blocks left out stay listed (a new playbook's Save opens Save as, never an overwrite)
		nextTick(() => markClean(droppedOnLoad.value, detachedOnLoad.value))
		resetHistory()
	}

	// "Test against alert #N" from the Debugger: re-point the builder at another alert. RB-3: only once its context
	// answers does it become the builder's alert (id, summary, customer lock and entities swapped together); a failed
	// load keeps the previous alert untouched and says why.
	async function testAgainstAlert(alertId: number): Promise<boolean> {
		return prefillFromAlert(alertId)
	}

	// Clicking a log entry selects and centres its block (the two-way sync with the Logs tab). An inner block of a
	// sub-playbook (D24) selects its sub-playbook block and opens the inspector's inner list on that row.
	function selectLogBlock(id: string) {
		const onCanvas = new Set(nodes.value.map(n => n.id))
		if (onCanvas.has(id)) {
			innerFocusId.value = null
			goToBlock(id)
			return
		}
		const outer = canvasBlockFor(id, onCanvas)
		if (!outer) return
		goToBlock(outer)
		innerFocusId.value = id
		const r = runNodes.value.find(x => x.node_id === id)
		if (r && (r.status === "awaiting_approval" || r.status === "awaiting_prompt" || r.status === "interrupted")) {
			mode.value = "run"
			ws.reveal("left")
		}
	}
	// A focus on an inner row belongs to its sub-playbook block: selecting another block drops it.
	watch(selectedId, id => {
		const f = innerFocusId.value
		if (f && outerBlockId(f) !== id) innerFocusId.value = null
	})

	function runAge(iso?: string | null): string {
		if (!iso) return ""
		const d = Date.parse(iso)
		if (Number.isNaN(d)) return ""
		const mins = Math.max(0, Math.round((Date.now() - d) / 60000))
		if (mins < 1) return "just now"
		if (mins < 60) return `${mins}m ago`
		const hrs = Math.round(mins / 60)
		if (hrs < 24) return `${hrs}h ago`
		return `${Math.round(hrs / 24)}d ago`
	}

	/** The parameter form's values from a saved `parameters` binding (string values only). */
	function savedParams(type: string, raw: unknown): Record<string, string> {
		if (type !== "copilot_action" && type !== "velociraptor_collect") return {}
		if (typeof raw !== "string" || !raw.trim()) return {}
		const out: Record<string, string> = {}
		for (const p of paramEntries(type, raw)) {
			if (p.kind === "literal" && p.name && p.name !== "parameters" && p.name !== "__proto__") out[p.name] = p.value
		}
		return out
	}

	// Puts a playbook (a saved one, a starter template, or SB-27D's inline use-case template) on the canvas: the blocks
	// rebuilt, a template arranged, names assigned, the edges, a clean slate (no run, no old issues) and its identity.
	function applyPlaybook(pb: PlaybookDetail) {
		// RB-15: the blocks this CoPilot can't rebuild, and only the edges whose two ends it can (none left dangling)
		const split = splitLoadable(pb.graph, t => !!own(defByType.value, t))
		// ...and no kept block may still read one: such inputs and for-each lists are cleared, and listed
		const droppedIds = new Set(split.dropped.map(d => d.id))
		const detached: DetachedBlock[] = []
		const rebuilt: FlowNode[] = []
		// The name a saved node carried (cleaned to a valid one, or null). Kept as "custom" only when it
		// survives re-numbering below; a repaired or filled name reads as auto, so it follows the action.
		const authoredOf: Record<string, string | null> = {}
		for (const gn of pb.graph.nodes || []) {
			const def = own(defByType.value, gn.type)
			if (!def) continue // a node type no longer in the library is skipped rather than breaking the load
			const authored = cleanName(gn.name)
			authoredOf[gn.id] = authored
			const kept = detachFromDropped(gn, droppedIds)
			if (kept.detached) detached.push(kept.detached)
			rebuilt.push({
				id: gn.id,
				type: "playbook",
				position: gn.position || { x: 80, y: 60 },
				data: {
					def,
					bindings: kept.inputs,
					result: null,
					params: savedParams(gn.type, gn.inputs?.parameters),
					// CF-8: a for-each list is never optional on the canvas, so an imported one loses `optional` / `default` here
					foreach: gn.foreach && !kept.foreachDropped ? { node: gn.foreach.node, path: gn.foreach.path ?? undefined } : null,
					name: authored ?? undefined,
					nameCustom: !!authored,
					notes: cleanNotes(gn.notes)
				}
			})
		}
		// A starter template (or a graph without positions) is auto-arranged. A saved playbook keeps its
		// author's positions exactly: DE-2's resolver checks them once the cards are measured (their painted
		// sizes, not a nominal box) and moves them, push-only, only when two actually overlap, saying so.
		// A saved playbook's graph may carry the flow direction its author used (meta.layout); read it so the
		// handles face the right way. localStorage stays authoritative for an unsaved canvas.
		const metaDir = (pb.graph as { meta?: { layout?: { direction?: string } } }).meta?.layout?.direction
		if ((metaDir === "LR" || metaDir === "TB") && metaDir !== layoutDirection.value) {
			// Apply the author's direction to the canvas, but don't persist it as the viewer's own preference.
			skipLayoutPersist = true
			layoutDirection.value = metaDir
		}
		if (pb.is_template || (pb.graph.nodes || []).some(gn => !gn.position)) {
			// A starter template, or any graph without saved positions, is auto-arranged from the run order
			// (reading pb.graph.edges — edges.value is set further below). at the nominal card size since the cards
			// are not on the canvas yet to measure.
			const graph = {
				nodes: rebuilt.map(n => ({ id: n.id, data: { bindings: n.data.bindings, foreach: n.data.foreach ?? null } })),
				edges: split.edges.map(e => ({ source: e.source, target: e.target }))
			}
			const { positions } = arrange(graph.nodes, graph.edges, { direction: layoutDirection.value })
			for (const n of rebuilt) n.position = own(positions, n.id) ?? n.position
		}
		// Give every block a stable, unique name — authored ones kept, the rest (and an older graph with
		// none) filled deterministically by position. A kept author name is custom; a repaired one is auto.
		const names = assignNames(rebuilt, nameOpts())
		for (const n of rebuilt) {
			n.data.name = own(names, n.id)
			n.data.nameCustom = nameCustomOnLoad(authoredOf[n.id] ?? null, own(names, n.id) ?? "")
		}
		nodes.value = rebuilt
		relayoutTerminals()
		edges.value = split.edges.map(e => brandEdge({ id: nanoid(6), source: e.source, target: e.target, branch: e.branch || undefined }))
		// A loaded playbook was never launched: drop any prior run so the End anchor/panel don't show it.
		resetRunState()
		// DE-2: arm the measured overlap check (after resetRunState, which clears the measurements, not this).
		loadPass = pb.is_template ? "view" : "saved"
		// D22: the last check judged another playbook; its marks never carry over.
		clearServerIssues()
		selectedId.value = null
		mode.value = loadMode
		loadMode = "build"
		adoptPlaybook(pb)
		// RB-15: a load that left blocks out stays dirty (the canvas is not the stored playbook)
		nextTick(() => markClean(split.dropped, detached))
		resetHistory()
		placement.setAddIndex(rebuilt.length)
		libraryOpen.value = false
		if (rebuilt.some(n => n.data.def.type === "velociraptor_collect")) loadCatalog()
		if (rebuilt.some(n => n.data.def.type === "copilot_action")) loadActions()
		if (rebuilt.some(n => n.data.def.type === "subplaybook")) loadPlaybookOptions()
		scheduleFit()
		// RB-15: never a plain "Loaded" when blocks were left out: name every one, and what a Save would do
		closeDroppedToast()
		if (split.dropped.length) {
			// only a playbook Save would replace says that saving removes them (a template's Save opens Save as)
			const overwrites = !!loadedId.value && isSavedPlaybook.value && canUpdateInPlace.value
			droppedToast = message.warning(droppedLoadToast(pb.name, split.dropped, { overwrites, detached }), { duration: 0, closable: true }) ?? null
		} else { message.success(`Loaded “${pb.name}”`)
}
	}

	// RB-4: the listed name of the playbook a row opens (a saved one or a starter), for the discard confirmation.
	// Null when the id isn't listed (the confirmation then says "this playbook", unquoted).
	function playbookNameFor(id: string): string | null {
		return [...templates.value, ...savedPlaybooks.value].find(p => p.id === id)?.name || null
	}
	function openConfirm(name: string | null) {
		const shown = name ? visibleText(name) : ""
		const subject = shown ? `“${shown}”` : "this playbook"
		return {
			title: `Open ${subject}?`,
			content: `You have unsaved changes. Opening ${subject} replaces the canvas and discards them.`,
			positiveText: "Open"
		}
	}
	// RB-30: a load refused while the block library has no answer: the catalogue's error first, Retry (back through the
	// load's own entry, so its discard confirmation applies again) and Close. One at a time: a newer one replaces it.
	function refuseUnloaded(subject: string, retry: () => unknown) {
		closeUnloadedDialog()
		unloadedDialog =
			dialog.error({
				...unloadedRefusal(subject, cat.sources.value.nodeTypes.error ?? null),
				onPositiveClick: () => {
					void retry()
				}
			}) ?? null
	}
	/**
	 * RB-30: whether the block library (GET /node-types) holds an answer, waiting for a request in flight (or asking once
	 * more after a failure). When it still has none the load is refused (refuseUnloaded) and the canvas left as it is: no
	 * block is ever called retired against an empty registry.
	 */
	async function blockLibraryReady(subject: string, retry: () => unknown): Promise<boolean> {
		if (nodeTypesHeld.value) return true
		blockLibraryWaits.value++
		let state: "held" | "missing" | "stale"
		try {
			state = await cat.ensureLoaded("nodeTypes")
		} finally {
			blockLibraryWaits.value--
		}
		if (state === "held") return !builderUnmounted
		// a logout (the session changed) or a builder already gone: nobody to tell, and no Retry bound to an old builder
		if (state === "stale" || builderUnmounted) return false
		refuseUnloaded(subject, retry)
		return false
	}
	async function fetchAndApply(id: string) {
		const cseq = ++canvasLoadSeq
		const name = playbookNameFor(id)
		const shown = name ? visibleText(name) : ""
		if (!(await blockLibraryReady(shown ? `“${shown}”` : "this playbook", () => loadPlaybook(id)))) return
		if (cseq !== canvasLoadSeq) return
		leaveApps()
		try {
			const res = await Api.playbooks.libraryItem(id)
			if (cseq !== canvasLoadSeq) return
			const pb = res.data.playbook
			if (!pb) return
			applyPlaybook(pb)
		} catch (err: unknown) {
			if (cseq !== canvasLoadSeq) return
			message.error(apiErrorText(err, "Couldn't load the playbook"))
		}
	}
	// A library row, a starter template or an "Open starter" link: asks first when the canvas has unsaved changes
	// (RB-4), and only then fetches and replaces the canvas.
	async function loadPlaybook(id: string, openIn: BuilderMode = "build") {
		await confirmDiscard(openConfirm(playbookNameFor(id)), () => {
			loadMode = openIn
			return fetchAndApply(id)
		})
	}

	/**
	 * SB-27D: a template offered for Shuffle's use-cases (GET /shuffle/usecases) comes with its graph inline, so it is
	 * put on the canvas exactly as a starter template is (unsaved; Save opens Save as; the analyst launches it), and never
	 * fetched from /library (its `shuffle-usecase:` id is not a library id). Then it is validated for the customer the
	 * use-cases were read for (the Run inputs' customer when set), so its category issues show at once.
	 */
	async function loadUsecaseTemplate(t: ShuffleUsecaseTemplate, customer: string | null) {
		if (typeof t?.id !== "string" || !t.id.startsWith(USECASE_ID_PREFIX)) return
		if (!t.graph || !Array.isArray(t.graph.nodes) || !Array.isArray(t.graph.edges)) return
		// RB-4: "Use template" on a canvas with unsaved changes asks first
		await confirmDiscard(openConfirm(t.name), () => applyUsecase(t, customer))
	}
	async function applyUsecase(t: ShuffleUsecaseTemplate, customer: string | null) {
		const cseq = ++canvasLoadSeq
		const shown = typeof t.name === "string" && t.name ? visibleText(t.name) : ""
		if (!(await blockLibraryReady(shown ? `“${shown}”` : "this template", () => loadUsecaseTemplate(t, customer)))) return
		if (cseq !== canvasLoadSeq) return
		leaveApps()
		applyPlaybook(t)
		await nextTick()
		const ctx = runContext()
		// forced: a Validate still in flight for the previous canvas must not swallow this one
		await validateWith({ ...ctx, customer_code: ctx.customer_code ?? (customer || null) }, true)
	}

	// --- sub-playbook picker (the subplaybook node's `playbook` input) ----------
	// Reads the catalogue's library answer (loaded at mount, for this alert).
	const playbookOptionsLoading = computed(() => cat.isLoading("library"))
	function loadPlaybookOptions() {
		cat.load("library")
	}
	function isSubplaybookInput(node: FlowNode, inp: PlaybookNodeInputDef): boolean {
		return node.data.def.type === "subplaybook" && inp.name === "playbook"
	}
	function currentSubplaybook(node: FlowNode): string {
		return literalValue(node, "playbook")
	}
	function onSelectSubplaybook(node: FlowNode, id: string | null) {
		node.data.bindings.playbook = id || ""
		refreshAutoName(node)
	}
	const subplaybookOptions = computed(() => {
		const groups: { type: string; label: string; key: string; children: { label: string; value: string }[] }[] = []
		if (templates.value.length) {
			groups.push({ type: "group", label: "Starter templates", key: "__tpl", children: templates.value.map(t => ({ label: visibleText(t.name), value: t.id })) })
		}
		if (savedPlaybooks.value.length) {
			groups.push({ type: "group", label: "Saved playbooks", key: "__saved", children: savedPlaybooks.value.map(p => ({ label: visibleText(p.name), value: p.id })) })
		}
		return groups
	})
	function subplaybookLabel(node: FlowNode): string {
		const id = currentSubplaybook(node)
		if (!id) return ""
		return [...templates.value, ...savedPlaybooks.value].find(p => p.id === id)?.name || id
	}

	// The one saved-graph payload (D18): Start/End anchors and derived edges stripped, positions rounded, the
	// flow direction in meta.layout. Shared by Save (PUT), Save as (POST), Export JSON and the dirty snapshot.
	function buildSavedGraph() {
		return savedGraphOf(nodes.value, edges.value, layoutDirection.value)
	}

	// D36: R20's 409 `in_use` (a delete, or a PUT moving the playbook to a customer that would break its
	// parents): the server's message, every parent the caller can see (untrusted, whole) and the hidden count.
	// A refused move refused the whole save: the dialog says which customer the playbook keeps, and offers to set the
	// Settings scope back to it (the edits stay on the canvas, unsaved) so the next Save can go through.
	function showInUse(
		info: { message: string; parents: PlaybookInUseParent[]; hidden: number },
		title: string,
		action: "delete" | "move" = "delete"
	) {
		const storedScope = pbStoredScope.value
		dialog.error({
			title,
			content: () =>
				h(InUseNotice, { message: info.message, parents: info.parents, hidden: info.hidden, action, storedScope }),
			positiveText: "OK",
			...(action === "move"
				? {
						negativeText: "Restore customer",
						onNegativeClick: () => {
							pbScope.value = storedScope
						}
					}
				: {})
		})
	}

	// Save (Ctrl/Cmd+S): update a saved, non-template playbook in place (PUT). With no such playbook loaded
	// (New, a template or a reopened run), or one this caller may not change (D36: a non-admin on a shared or
	// another analyst's playbook, which R20 refuses), Save opens Save as instead. The backend's checks are the
	// authority — a 403 surfaces its {message} in a toast and nothing is adopted.
	// RB-15: a "Save without them?" confirmation is open (Save and Ctrl+S wait for its answer).
	let confirmingDropSave = false
	// RB-38: what a save sent: the canvas it was built from (canvasGen), the exact graph bytes and the identity. Its
	// answer sets the baseline to THAT, never to the canvas as it is when the answer arrives.
	interface SentSave {
		gen: number
		graphKey: string
		identity: SaveIdentity
	}
	function takeSentSave(): SentSave {
		return { gen: canvasGen, graphKey: JSON.stringify(buildSavedGraph()), identity: identityOf() }
	}
	// RB-38: once a save's answer was adopted. Every identity field the analyst edited while the request was in flight
	// gets the analyst's value back (a rename typed meanwhile is kept), and the baseline is what was stored, so those
	// edits, and any canvas edit made meanwhile, stay unsaved.
	function settleSave(sent: SentSave, live: SaveIdentity) {
		const stored = identityOf()
		if (live.name !== sent.identity.name) pbName.value = live.name
		if (live.description !== sent.identity.description) pbDescription.value = live.description
		if (JSON.stringify(live.tags) !== JSON.stringify(sent.identity.tags)) pbTags.value = [...live.tags]
		if ((live.scope || null) !== (sent.identity.scope || null)) pbScope.value = live.scope
		markClean()
		baseline.value = savedSnapshot(sent.graphKey, stored)
	}
	async function saveInPlace() {
		// RB-38: one save at a time (Ctrl/Cmd+S or a click while one is in flight does nothing)
		if (saving.value) return
		const id = loadedId.value
		if (!id || !isSavedPlaybook.value || !canUpdateInPlace.value) {
			openSaveAs()
			return
		}
		if (!nodes.value.length) {
			message.warning("Add some blocks first")
			return
		}
		// RB-15: blocks the load left out would vanish from the stored playbook: ask first, listing every one, and offer
		// Save as copy (the stored one kept as it is). One confirmation at a time: a second Save / Ctrl+S while it is
		// open does nothing, so two confirmations can never send two PUTs.
		if (droppedOnLoad.value.length) {
			if (confirmingDropSave) return
			confirmingDropSave = true
			const c = droppedSaveConfirm(pbName.value || "this playbook", droppedOnLoad.value, detachedOnLoad.value)
			let inst: DialogReactive | null = null
			const settle = () => {
				confirmingDropSave = false
			}
			const close = () => {
				settle()
				inst?.destroy()
			}
			const confirm = () => {
				close()
				void putInPlace(id)
			}
			const asCopy = () => {
				close()
				openSaveAs()
			}
			const btn = (test: string, label: string, onClick: () => void, type?: "warning") =>
				h(NButton, { size: "small", type, "data-test": test, onClick }, { default: () => label })
			inst =
				dialog.warning({
					title: c.title,
					content: () => h("div", { style: "white-space: pre-wrap; overflow-wrap: anywhere" }, c.lines.join("\n")),
					action: () =>
						h("div", { style: "display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px" }, [
							btn("dropsave-cancel", "Cancel", close),
							btn("dropsave-copy", c.copyText, asCopy),
							btn("dropsave-confirm", c.positiveText, confirm, "warning")
						]),
					onClose: settle,
					onMaskClick: settle,
					onEsc: settle,
					onAfterLeave: settle
				}) ?? null
			return
		}
		await putInPlace(id)
	}
	// The PUT itself (Save in place), once any RB-15 confirmation is answered.
	async function putInPlace(id: string) {
		// RB-38: one save at a time
		if (saving.value) return
		saving.value = true
		// D22: the canvas this save is judged on, and its answer's token.
		const basis = currentBasis()
		const seq = ++issueSeq
		// RB-38: what is sent (a copy: the reactive bindings may change before the request is serialized)
		const sent = takeSentSave()
		const sentName = sent.identity.name.trim() || "Untitled playbook"
		const graph: ReturnType<typeof savedGraphOf> = JSON.parse(sent.graphKey)
		const deletedBefore = deletedIds.has(id)
		try {
			const res = await Api.playbooks.updateLibrary(id, {
				name: sentName,
				description: sent.identity.description || undefined,
				tags: sent.identity.tags,
				customer_code: sent.identity.scope || null,
				graph
			})
			const pb = res.data.playbook
			cat.reload("library")
			// the stored name, never a rename typed while the PUT was in flight
			const storedName = visibleText(pb?.name || sentName)
			// RB-38: the playbook was deleted while the PUT was in flight: the save reached it first, but it is gone now
			if (!deletedBefore && deletedIds.has(id)) {
				message.warning(`Saved “${storedName}” before it was deleted: it is no longer saved anywhere.`, { closable: true, duration: 10000 })
				return
			}
			message.success(`Saved “${storedName}”`)
			// RB-38: a Clear, another canvas, or this playbook deleted (detached) meanwhile: the save is told, nothing adopted
			if (sent.gen !== canvasGen || loadedId.value !== id) return
			const live = identityOf()
			if (pb) {
				adoptPlaybook(pb)
			} else {
				pbName.value = sent.identity.name
				pbDescription.value = sent.identity.description
				pbTags.value = [...sent.identity.tags]
				pbScope.value = sent.identity.scope
			}
			settleSave(sent, live)
			// The save's warnings (an empty set clears stale error marks: the save passed validation).
			const warn = parseServerIssues(pb?.warnings)
			if (recordServer(seq, { source: "save", issues: warn, basis }) && warn.length) openIssues()
		} catch (err: unknown) {
			const inUse = inUseFromError(err)
			if (inUse) {
				if (seq === issueSeq) showInUse(inUse, "Playbook in use: nothing was saved", "move")
				return
			}
			message.error(apiErrorText(err, "Couldn't update the playbook"))
			const found = issuesFromError(err)
			if (found && recordServer(seq, { source: "save", issues: found, basis }, true)) openIssues()
		} finally {
			saving.value = false
		}
	}

	// Save as copy (POST): a new library row, never touching the loaded one. Prefills the modal name with
	// "<name> copy".
	// D36: the modal's scope opens on the customer in context (initialSaveScope: never Shared for a non-admin);
	// a refused retry keeps the analyst's pick with the typed name.
	function openSaveAs() {
		// After a refused Save as, the name the analyst typed is kept for the retry.
		// RB-38: a canvas detached from its deleted playbook copies nothing: its own name is offered as it is
		const detached = detachedGen === canvasGen && loadedKind.value === "new"
		if (!keepSaveName || !saveName.value.trim()) saveName.value = pbName.value ? (detached ? pbName.value : `${pbName.value} copy`) : ""
		if (!keepSaveName) {
			saveAsScope.value = defaultSaveScope.value
		}
		keepSaveName = false
		loadScopeCustomers()
		saveAsOpen.value = true
	}
	async function saveAsCopy(rawName: string) {
		// RB-38: one save at a time (a second Enter, click or Ctrl/Cmd+S while one is in flight does nothing)
		if (saving.value) return
		const name = rawName.trim()
		if (!name) {
			message.warning("Name the playbook first")
			return
		}
		if (!nodes.value.length) {
			message.warning("Add some blocks first")
			return
		}
		// R20: only an admin may save a shared playbook, so a non-admin must name a customer.
		const scope = (saveAsScope.value ?? "").trim() || null
		if (!isAdmin.value && !scope) {
			message.warning("Pick a customer for this playbook")
			return
		}
		saving.value = true
		// D22: the canvas this save is judged on, and its answer's token.
		const basis = currentBasis()
		const seq = ++issueSeq
		// RB-38: what is sent (a copy: the reactive bindings may change before the request is serialized)
		const sent = takeSentSave()
		const graph: ReturnType<typeof savedGraphOf> = JSON.parse(sent.graphKey)
		try {
			const res = await Api.playbooks.saveLibrary({
				name,
				description: sent.identity.description || undefined,
				tags: sent.identity.tags,
				graph,
				// The scope the modal's picker shows (saveAsScope; "" = Shared, an admin's choice only), never another
				// value silently: the modal used to display "Shared" while this sent the alert's customer.
				customer_code: scope
			})
			const pb = res.data.playbook
			saveAsOpen.value = false
			saveName.value = ""
			cat.reload("library")
			message.success(`Saved “${visibleText(name)}”`)
			// RB-38: a Clear or another canvas meanwhile: the copy is saved and told, but never adopted by this canvas
			if (sent.gen !== canvasGen) return
			const live = identityOf()
			if (pb) {
				adoptPlaybook(pb)
			} else {
				pbName.value = name
				pbScope.value = scope
				loadedKind.value = "saved"
			}
			// the copy's name and customer are the modal's; a Settings edit made meanwhile is still the analyst's
			settleSave(sent, live)
			const warn = parseServerIssues(pb?.warnings)
			if (recordServer(seq, { source: "save", issues: warn, basis }) && warn.length) openIssues()
		} catch (err: unknown) {
			message.error(apiErrorText(err, "Couldn't save the playbook"))
			const found = issuesFromError(err)
			if (found && recordServer(seq, { source: "save", issues: found, basis }, true)) {
				// Close the modal so the rings and the issues panel are in view; the typed name is kept for the retry.
				saveAsOpen.value = false
				keepSaveName = true
				openIssues()
			}
		} finally {
			saving.value = false
		}
	}

	// Save (Ctrl/Cmd+S and the primary Save button): update in place when a saved playbook is loaded, else Save as.
	// RB-38: nothing while a save is in flight; with Save as open it submits it (the typed name and the picked customer),
	// never reopening it over them.
	function saveOrSaveAs() {
		if (saving.value) return
		if (saveAsOpen.value) {
			void saveAsCopy(saveName.value)
			return
		}
		if (isSavedPlaybook.value && canUpdateInPlace.value) saveInPlace()
		else openSaveAs()
	}

	// Export JSON: download the saved-graph shape (names + meta, Start/End already stripped) as a file.
	function exportJson() {
		const json = JSON.stringify(buildSavedGraph(), null, 2)
		const base = (pbName.value || "playbook").replace(/[^\w.-]+/g, "_")
		const filename = `${base || "playbook"}.json`
		if (typeof document === "undefined") return
		const blob = new Blob([json], { type: "application/json" })
		const url = URL.createObjectURL(blob)
		const a = document.createElement("a")
		a.href = url
		a.download = filename
		document.body.appendChild(a)
		a.click()
		a.remove()
		URL.revokeObjectURL(url)
	}

	// Delete a saved playbook — confirmed first, naming it and how many playbooks use it (D36); it cannot be
	// undone. R20's 409 `in_use` shows its parents and deletes nothing; any other refusal its {message}.
	function deletePlaybook(p: Pick<PlaybookSummary, "id" | "name" | "used_by">) {
		const id = p.id
		const name = p.name
		dialog.warning({
			title: "Delete playbook",
			content: deleteConfirmText(name, p.used_by ?? 0),
			positiveText: "Delete",
			negativeText: "Cancel",
			onPositiveClick: async () => {
				try {
					await Api.playbooks.deleteLibrary(id)
					deletedIds.add(id)
					// The loaded playbook is gone: a later Save must not PUT to a deleted row.
					if (loadedId.value === id && loadedKind.value === "saved") {
						loadedId.value = null
						loadedKind.value = "new"
						pbStoredScope.value = null
						pbUsedBy.value = null
						// RB-38: the metadata of a row that no longer exists
						pbCreatedBy.value = null
						pbUpdatedAt.value = null
						if (!nodes.value.length) {
							// nothing on the canvas to keep: an empty, unattached canvas
							markClean()
							message.success(`Deleted “${visibleText(name)}”`)
						} else {
							// RB-38: the canvas is now the only copy. It reads unsaved, so Save opens Save as and leaving, reloading or
							// replacing it asks first. The blocks its load left out (RB-15) were only in the stored playbook: gone with it.
							const lost = droppedOnLoad.value.length
							droppedOnLoad.value = []
							detachedOnLoad.value = []
							closeDroppedToast()
							baseline.value = DETACHED_BASELINE
							detachedGen = canvasGen
							const lostText = lost
								? ` The ${lost === 1 ? "block" : `${lost} blocks`} left out when it was opened ${lost === 1 ? "is" : "are"} gone with it.`
								: ""
							message.warning(
								`Deleted “${visibleText(name)}”. The canvas still shows it, but it is no longer saved anywhere: use Save as to keep it.${lostText}`,
								{ closable: true, duration: 10000 }
							)
						}
					} else {
						message.success(`Deleted “${visibleText(name)}”`)
					}
					cat.reload("library")
				} catch (err: unknown) {
					const inUse = inUseFromError(err)
					if (inUse) showInUse(inUse, "Playbook in use: nothing was deleted")
					else message.error(apiErrorText(err, "Couldn't delete the playbook"))
				}
			}
		})
	}

	// --- pre-fill from an alert (?alert=ID) ------------------------------------
	// `fill` false (RB-30: a reopened run's alert) only offers the value: the run's own values stay what a launch sends.
	function addCandidate(type: string, value: string, source: string, fill = true) {
		if (!ENTITY_KEYS.has(type)) return // only known entity types (never an inherited name such as "constructor")
		const v = (value || "").trim()
		if (!v) return
		const list = (candidates[type] ||= [])
		if (!list.some(c => c.value === v)) list.push({ value: v, source })
		if (fill && !entities[type]) entities[type] = v // the first candidate becomes the active value
	}

	// RB-30: the run inputs set to exactly these values (each known entity's string value; every other one emptied).
	function setEntities(values: Record<string, unknown> | null | undefined) {
		for (const key of ENTITY_TYPES) entities[key.key] = ""
		for (const [k, v] of Object.entries(values || {})) {
			if (ENTITY_KEYS.has(k) && typeof v === "string") entities[k] = v
		}
	}

	// Map a host's free-form OS string ("Windows 10", "Ubuntu 22.04", "macOS 13") to a catalogue filter
	// value. "artifact" uses the Velociraptor OS vocabulary (MacOS); "tech" uses the CoPilot Action one (macOS).
	function mapHostOs(os: string, kind: "artifact" | "tech"): string | null {
		const s = os.toLowerCase()
		if (s.includes("windows")) return "Windows"
		if (/linux|ubuntu|debian|centos|red ?hat|rhel|fedora|suse/.test(s)) return "Linux"
		if (/mac|darwin|osx/.test(s)) return kind === "tech" ? "macOS" : "MacOS"
		return null
	}

	// RB-3: empties the run inputs that came from the alert (a value that is one of its candidates; every entity with
	// `all`) and drops its candidates. A value the analyst typed over the alert's is kept unless `all`.
	function clearAlertInputs(all: boolean) {
		for (const { key } of ENTITY_TYPES) {
			const list = candidates[key] || []
			if (all || list.some(c => c.value === entities[key])) entities[key] = ""
			Reflect.deleteProperty(candidates, key)
		}
	}

	// Loads an alert's context and, only when it answers, makes it the builder's alert: the entities and candidates of
	// the previous one cleared, then the id, summary, customer and lock set together and the new values pre-filled.
	// A failure (deleted, another tenant's, unreachable) keeps the previous alert untouched and shows the server's
	// message. Answers older than the latest load (or than Clear alert) are dropped. Resolves true when applied.
	// RB-30: `run` (a reopened run's alert): the run inputs already hold the run's values (adoptRunContext set them, and
	// any edit made while this loads stays); the alert's own entities and correlation pivots are only offered as
	// candidates. An alert now filed under another customer than the run's is not loaded: its customer never replaces the
	// run's while the run's values are filled in. A failure (or that) says the run launches with no alert (its customer and
	// values stay), as a warning: the run itself opened.
	async function prefillFromAlert(alertId: number, opts: { run?: { customer: string | null } } = {}): Promise<boolean> {
		const seq = ++alertSeq
		alertLoading.value = true
		alertLoadingId.value = alertId
		const fallback = `Couldn't load alert #${alertId}`
		function settle() {
			alertLoading.value = false
			alertLoadingId.value = null
		}
		// `why` (a run's alert only): the whole first sentence, in place of the server's text and "couldn't be loaded"
		function failed(text: string, why?: string): boolean {
			settle()
			if (opts.run) {
				const cust = customerCode.value ? `, for customer ${visibleText(customerCode.value)}` : ""
				const first = why ?? `${text}. This run's alert #${alertId} couldn't be loaded`
				message.warning(`${first}, so Run launches with no alert${cust}, with this run's inputs.`)
			} else {
				message.error(text)
			}
			// an id set before anything answered (?alert= at mount) never points at an alert that isn't shown
			if (!alertSummary.value) launchedAlertId.value = null
			syncAlertQuery()
			return false
		}
		let ctx: AlertContext | null | undefined
		try {
			const res = await Api.playbooks.alertContext(alertId)
			ctx = res.data?.context
		} catch (err: unknown) {
			if (seq !== alertSeq) return false
			return failed(apiErrorText(err, fallback))
		}
		if (seq !== alertSeq) return false
		if (!ctx) return failed(fallback)
		const runCustomer = opts.run?.customer || null
		if (opts.run && runCustomer && ctx.customer_code !== runCustomer) {
			return failed(fallback, `This run's alert #${alertId} now belongs to another customer than the run's and isn't loaded`)
		}
		if (opts.run) {
			// the run's values (and any edit made meanwhile) stay; only stale candidates go
			for (const { key } of ENTITY_TYPES) Reflect.deleteProperty(candidates, key)
		} else {
			clearAlertInputs(true)
		}
		resetAlertOsFilters()
		launchedAlertId.value = alertId
		alertSummary.value = {
			alert_id: ctx.alert_id,
			alert_name: ctx.alert_name,
			source: ctx.source,
			customer_code: ctx.customer_code,
			status: ctx.status,
			severity: ctx.severity,
			opened_at: ctx.opened_at,
			created: ctx.created,
			dropped_iocs: typeof ctx.dropped_iocs === "number" && ctx.dropped_iocs > 0 ? ctx.dropped_iocs : 0
		}
		alertCollectors.value = collectorNames(ctx.assets)
		customerCode.value = ctx.customer_code
		customerLocked.value = true
		syncAlertQuery()
		for (const e of ctx.entities) addCandidate(e.type, e.value, e.source, !opts.run)
		// Default the collect/action catalogue filters to the alert host's OS (a convenience; the
		// analyst can still pick any platform). First enrolled host with a known OS wins.
		// PB-4: a collector asset (the Wazuh manager that received the event) is never the endpoint, so its OS is skipped.
		const hostOs = endpointHostOs(ctx.assets)
		if (hostOs) {
			const artifactOs = mapHostOs(hostOs, "artifact")
			const techOs = mapHostOs(hostOs, "tech")
			if (artifactOs) catalogOsFilter.value = artifactOs
			if (techOs) actionTechFilter.value = techOs
			alertOsFilters = { artifact: artifactOs, tech: techOs }
		}
		// PB-12: the correlation incident's pivots are other alerts' raw values (possibly attacker-typed, or another host)
		// that never passed the alert context's rules, so they are only offered as chips, never filled into a run input: a
		// chip the analyst clicks becomes a typed value. Added only while this alert is still the builder's, so an older
		// alert's pivots never land on a newer one. Run and Dry run wait for this best-effort read too (alertLoading stays
		// on), so the chips are in before a run starts.
		try {
			const cc = ctx.customer_code
			if (cc) {
				const inc = await Api.correlation.incidentForAlert(cc, alertId)
				if (seq === alertSeq) {
					for (const p of inc.data?.incident?.pivots || []) {
						if (p.type && p.value) addCandidate(p.type, p.value, "correlation", false)
					}
				}
			}
		} catch {
			// correlation is best-effort
		} finally {
			if (seq === alertSeq) settle()
		}
		return true
	}

	/**
	 * RB-30: a reopened run's alert, customer and entities become the builder's, so a relaunch (and Edit as new playbook)
	 * sends exactly the run's context: never its host, IP or user under another alert's id and customer. When the run's
	 * alert already is the builder's (loaded, nothing loading), only the entities are restored. Otherwise the builder's
	 * alert is dropped at once (an older load never lands), the run's customer set and its alert loaded (Run and Dry run
	 * wait for it; its entities are offered as candidates, the run's values kept). `moved` when the launch target moved;
	 * `alertLoad` the load of the run's alert (null when none was started).
	 */
	function adoptRunContext(st: PlaybookRunStatusResponse): { moved: boolean; runAlert: number | null; alertLoad: Promise<boolean> | null } {
		const prev = { alertId: launchedAlertId.value, customer: customerCode.value || null }
		const raw = st.alert_id
		const runAlert = typeof raw === "number" && Number.isSafeInteger(raw) && raw > 0 ? raw : null
		const values: Record<string, string> = {}
		for (const [k, v] of Object.entries(st.entities || {})) {
			if (ENTITY_KEYS.has(k) && typeof v === "string") values[k] = v
		}
		const same = runAlert !== null && launchedAlertId.value === runAlert && alertSummary.value?.alert_id === runAlert && !alertLoading.value
		if (same) {
			setEntities(values)
			return { moved: false, runAlert, alertLoad: null }
		}
		alertSeq++
		alertLoading.value = false
		alertLoadingId.value = null
		clearAlertInputs(true)
		resetAlertOsFilters()
		alertSummary.value = null
		alertCollectors.value = []
		customerLocked.value = false
		launchedAlertId.value = runAlert
		customerCode.value = typeof st.customer_code === "string" ? st.customer_code : ""
		setEntities(values)
		syncAlertQuery()
		const runCustomer = customerCode.value || null
		const alertLoad = runAlert !== null ? prefillFromAlert(runAlert, { run: { customer: runCustomer } }) : null
		return { moved: prev.alertId !== runAlert || prev.customer !== runCustomer, runAlert, alertLoad }
	}

	/**
	 * RB-30: says once that a reopened run moved the launch target, worded by case. A run of no alert says so at once; a
	 * run's alert only once it loaded and is still the builder's (a failed or refused load has its own warning, never
	 * this). The customer named is the one runContext() sends then.
	 */
	function announceRunTarget(adopted: { moved: boolean; runAlert: number | null; alertLoad: Promise<boolean> | null }) {
		if (!adopted.moved) return
		const runAlert = adopted.runAlert
		if (runAlert === null) {
			const cc = customerCode.value
			message.info(
				cc
					? `The builder now launches for customer ${visibleText(cc)} with no alert, as this run was launched`
					: "The builder now launches with no alert and no customer, as this run was launched"
			)
			return
		}
		void adopted.alertLoad?.then(ok => {
			if (!ok || launchedAlertId.value !== runAlert || alertSummary.value?.alert_id !== runAlert || alertLoading.value) return
			message.info(`The builder now launches for ${launchTargetText()}, the alert this run was launched for`)
		})
	}

	/** RB-30: the alert and customer the next launch sends (runContext()), as text; untrusted codes through visibleText. */
	function launchTargetText(): string {
		return contextTargetText(launchedAlertId.value, customerCode.value || null)
	}

	// RB-3: the catalogue filters the previous alert set go back to all platforms (unless the analyst changed them since).
	function resetAlertOsFilters() {
		if (alertOsFilters.artifact && catalogOsFilter.value === alertOsFilters.artifact) catalogOsFilter.value = null
		if (alertOsFilters.tech && actionTechFilter.value === alertOsFilters.tech) actionTechFilter.value = null
		alertOsFilters = { artifact: null, tech: null }
	}

	// RB-3: the page's `?alert=` names the builder's alert (or none), so a reload or a copied link never brings back
	// an alert that was switched away from, cleared or failed to load. A replace: no history entry of its own.
	function syncAlertQuery() {
		const want = launchedAlertId.value != null ? String(launchedAlertId.value) : null
		const have = typeof route.query.alert === "string" ? route.query.alert : null
		if (want === have) return
		const query = { ...route.query }
		if (want == null) Reflect.deleteProperty(query, "alert")
		else query.alert = want
		// as appsRoute.ts writes the query: vue-router resolves a failed navigation rather than rejecting it
		void router.replace({ query })
	}

	// RB-3: "Clear alert": the builder no longer acts on an alert. Its id, summary and lock go, with the customer it
	// locked and the run inputs pre-filled from it (values the analyst typed stay). A load still in flight never lands.
	function clearAlert() {
		alertSeq++
		alertLoading.value = false
		alertLoadingId.value = null
		clearAlertInputs(false)
		resetAlertOsFilters()
		if (customerLocked.value) customerCode.value = ""
		launchedAlertId.value = null
		alertSummary.value = null
		alertCollectors.value = []
		customerLocked.value = false
		syncAlertQuery()
	}

	// The top bar's alert chip selects the Start block, whose Configure pane holds the run inputs (D10): un-rail
	// the Build pane so they show.
	function showRunInputs() {
		mode.value = "run"
		runInputsOpen.value = true
		ws.reveal("left")
	}
	/**
	 * SH11: "Open Start · run inputs" from a Shuffle status that names no customer: back to the editor (from the Apps
	 * page), Start's run inputs shown, and the customer field focused (else the first focusable thing of the Start view,
	 * so focus never falls to <body> when the clicked button unmounts with the Apps page). Leaving the Apps page is a
	 * router navigation: the editor stays `inert` until the route has changed, and focus() inside an inert subtree does
	 * nothing, so the focus waits until the editor is uncovered; then two ticks, as the pane may expand from its rail.
	 */
	function focusRunInputsField() {
		if (typeof document === "undefined") return
		const field = document.querySelector<HTMLElement>('[data-run-input="customer"] input:not([disabled])')
		if (field) {
			field.focus()
			return
		}
		document
			.querySelector(".rb-run-inputs")
			?.querySelector<HTMLElement>("input:not([type=hidden]):not([disabled]), textarea:not([disabled]), button:not([disabled]), [tabindex]:not([tabindex=\"-1\"])")
			?.focus()
	}
	function openRunInputs() {
		const covered = editorCovered.value
		leaveApps()
		showRunInputs()
		const focusLater = () => nextTick(() => nextTick(focusRunInputsField))
		if (!covered) {
			focusLater()
			return
		}
		let stop: (() => void) | null = null
		let expiry: ReturnType<typeof setTimeout> | null = null
		stop = watch(editorCovered, isCovered => {
			if (isCovered) return
			stop?.()
			if (expiry) clearTimeout(expiry)
			focusLater()
		})
		// a navigation that never lands (blocked by a guard) must not leave a watcher behind
		expiry = setTimeout(() => stop?.(), 5000)
	}

	// --- D10: the Start / End anchors, the dashed data-dependency edges, and which pane the left side shows ----
	// The builder's `nodes`/`edges` stay terminal-free; `flowNodes`/`flowEdges` overlay the anchors and the
	// derived edges for the canvas only, and their setters strip them back out (so a drag, connect or delete
	// writes only real blocks). The terminal objects carry no selection or run state, so entity edits and
	// polling don't rebuild them.
	interface TerminalFlowNode {
		id: string
		type: "terminal"
		position: { x: number; y: number }
		draggable: false
		connectable: false
		deletable: false
		selectable: true
		data: { kind: "start" | "end" }
		// RB-40: said as Start / End, described by the builder's own block keys (never Vue Flow's)
		ariaLabel?: string
		domAttributes?: { "aria-describedby"?: string }
	}
	const startNode = computed<TerminalFlowNode>(() => ({
		id: START_ID,
		type: "terminal",
		position: terminalLayout.value.start,
		draggable: false,
		connectable: false,
		deletable: false,
		selectable: true,
		data: { kind: "start" },
		ariaLabel: "Start",
		domAttributes: { "aria-describedby": CANVAS_TERMINAL_KEYS_ID }
	}))
	const endNode = computed<TerminalFlowNode>(() => ({
		id: END_ID,
		type: "terminal",
		position: terminalLayout.value.end,
		draggable: false,
		connectable: false,
		deletable: false,
		selectable: true,
		data: { kind: "end" },
		ariaLabel: "End",
		domAttributes: { "aria-describedby": CANVAS_TERMINAL_KEYS_ID }
	}))
	// RB-40: every block is said by its visible name and described by the builder's block keys (withA11y hands back the
	// same object once Vue Flow wrote the fields back into `nodes`, so this copies nothing on a drag)
	const flowNodes = computed<((FlowNode & A11yAttrs) | TerminalFlowNode)[]>({
		get: () => [
			startNode.value,
			...nodes.value.map(n => withA11y<FlowNode & A11yAttrs>(n, visibleText(nodeLabels.value[n.id] ?? n.id), CANVAS_BLOCK_KEYS_ID)),
			endNode.value
		],
		set: next => {
			nodes.value = next.filter(n => !isTerminalId(n.id)) as FlowNode[]
		}
	})
	// DE-6: the Start → roots and leaves → End spine goes first, so Vue Flow draws it under the real edges; the setter's
	// isVirtualEdge filter drops it, so it never reaches `edges` (and so never a save, launch, dry run or export).
	// RB-40: every connection is named from its blocks' visible names ("Connection from X to Y, True branch"), never Vue
	// Flow's "Edge from <id> to <id>"; a real one is described by the builder's edge keys (the spine and data links can't
	// be focused). The payloads project their fields explicitly, so these never reach a save, launch or export.
	const flowEdges = computed<((FlowEdge | DerivedEdge | SpineEdge) & A11yAttrs)[]>({
		get: () =>
			[...spineEdges(nodes.value, edges.value), ...flowEdgesFor(edges.value, nodes.value, dataLinksVisible.value)].map(e =>
				withA11y<(FlowEdge | DerivedEdge | SpineEdge) & A11yAttrs>(e, edgeAriaLabel(e, nodeLabels.value), isVirtualEdge(e) ? null : CANVAS_EDGE_KEYS_ID)
			),
		set: next => {
			edges.value = next.filter(e => !isVirtualEdge(e)) as FlowEdge[]
		}
	})
	// DE-4: the skips of the run on the canvas only deferred behind an open block (nothing decided yet), judged on the
	// run's own (expanded) graph, as runRecovery's cancel preview does. Its own computed, so a drag never recomputes it.
	const runDeferredSkips = computed<Set<string>>(() => {
		const st = runStatus.value
		const typeById = new Map<string, string>()
		for (const g of st?.graph?.nodes || []) typeById.set(g.id, g.type)
		for (const r of runNodes.value) {
			if (!typeById.has(r.node_id)) typeById.set(r.node_id, r.node_type)
		}
		return deferredSkipIds(st?.graph ?? null, runNodes.value, {
			runOpen: runIsOpen(st?.status),
			isChange: id => riskOfType(typeById.get(id) ?? "") === "change"
		})
	})
	// DE-4: the edges and blocks the run on the canvas had (null = no recorded graph: every edge is the run's), so an
	// edge drawn after the run never shows a path that run never took. `list` keeps the run's own edges, to match a
	// canvas edge that touches a sub-playbook block (inlined there under `<id>/`) against the edges it became.
	const runGraphKeys = computed<{
		edges: Set<string>
		nodes: Set<string>
		list: { source: string; target: string; branch: string }[]
		failureSources: Set<string>
		types: Map<string, string>
		looped: Set<string>
	} | null>(() => {
		const g = runStatus.value?.graph
		if (!g || !Array.isArray(g.edges)) return null
		const list = g.edges.map(e => ({ source: e.source, target: e.target, branch: e.branch ?? "" }))
		const types = new Map<string, string>()
		for (const n of g.nodes || []) types.set(n.id, n.type)
		return {
			edges: new Set(list.map(e => `${e.source}>${e.target}:${e.branch}`)),
			nodes: new Set((g.nodes || []).map(n => n.id)),
			list,
			failureSources: new Set(list.filter(e => e.branch === FAILURE_BRANCH).map(e => e.source)),
			types,
			// RB-2: the logic blocks the run had a for-each on (refused there: they take no edge)
			looped: new Set((g.nodes || []).filter(n => isLoopedLogic(n)).map(n => n.id))
		}
	})
	// CF-7 + DE-4: how each real edge fared in the run on the canvas: taken, going through now, not taken (a branch or
	// a failure decided it), or neither path after an unknown outcome; null draws the edge as before. Read only: no run
	// state is ever written into the edges, so the saved, launched and exported graphs never change.
	const edgeRunStates = computed(() => {
		const byId = new Map(nodes.value.map(n => [n.id, n]))
		const keys = runGraphKeys.value
		const deferred = runDeferredSkips.value
		const rows = new Map(runNodes.value.map(r => [r.node_id, r]))
		// a sub-playbook block on the canvas is inlined in the run's graph (`<id>/<inner id>`), never there by its own id
		const isSubOffGraph = (id: string) => !!keys && !keys.nodes.has(id) && byId.get(id)?.data.def.type === "subplaybook"
		const endMatches = (canvasId: string, runId: string) => (isSubOffGraph(canvasId) ? runId.startsWith(`${canvasId}/`) : runId === canvasId)
		// the run's own edges a canvas edge became: itself, or the bridges into and out of an inlined sub-playbook
		const runEdgesOf = (e: { source: string; target: string; branch?: string | null }) => {
			if (!keys) return []
			const br = e.branch ?? ""
			return keys.list.filter(r => r.branch === br && endMatches(e.source, r.source) && endMatches(e.target, r.target))
		}
		return edgeOutcomes(edges.value, id => byId.get(id)?.data.result ?? null, {
			dryRun: runDry.value || runStatus.value?.dry_run === true,
			isChange: id => riskOfType(byId.get(id)?.data.def.type ?? "") === "change",
			isJoin: id => byId.get(id)?.data.def.type === "join",
			// RB-2: a looped logic block takes none of its edges (the run's own graph when it has one, else the canvas)
			closes: id => {
				if (keys) return keys.looped.has(id)
				const n = byId.get(id)
				return !!n && isLoopedLogic({ type: n.data.def.type, foreach: n.data.foreach })
			},
			// a sub-playbook block's skip is deferred when any skip inside it is
			isDeferred: id => deferred.has(id) || (isSubOffGraph(id) && [...deferred].some(d => d.startsWith(`${id}/`))),
			ranEdge: e => {
				if (!keys) return true
				if (!isSubOffGraph(e.source) && !isSubOffGraph(e.target)) return keys.edges.has(`${e.source}>${e.target}:${e.branch ?? ""}`)
				return runEdgesOf(e).length > 0
			},
			// an edge out of a sub-playbook block is taken from the block inside it the run left from (its exit Join,
			// or its one last block), never from the block's rollup
			takesOf: e => {
				if (!keys || !isSubOffGraph(e.source)) return undefined
				let undecided = false
				for (const r of runEdgesOf(e)) {
					const row = rows.get(r.source)
					const type = keys.types.get(r.source) ?? row?.node_type ?? ""
					const t = edgeTakenInRun(r.branch || null, row, {
						change: riskOfType(type) === "change",
						failureRouted: keys.failureSources.has(r.source)
					})
					if (t === true) return true
					if (t === null) undecided = true
				}
				return undecided ? null : false
			}
		})
	})
	// Which pane the left side shows: the run inputs (Start), the run outcome (End), a block's config, or Add.
	const leftView = computed(() => leftViewFor(selectedId.value, !!selectedNode.value))
	// The Start and End cards' views: Start shows the alert, customer and the set run inputs; End shows the
	// writes/changes before a run, progress while it runs, then the outcome sentence.
	const terminalViews = computed<Record<string, TerminalView>>(() => {
		const si = startInputRows(entities, ENTITY_TYPES)
		const start: TerminalView = {
			kind: "start",
			alertId: alertSummary.value?.alert_id ?? null,
			alertName: alertSummary.value?.alert_name ?? "",
			customer: customerCode.value || alertSummary.value?.customer_code || "",
			rows: si.rows,
			unsetCount: si.unsetCount
		}
		let end: TerminalView
		if (running.value && runProgress.value) {
			end = { kind: "end", phase: "running", chips: [], progress: runProgress.value, outcome: null }
		} else if (runStatus.value) {
			const s = runStatus.value
			end = { kind: "end", phase: "outcome", chips: [], progress: null, outcome: runOutcomeText(s.status, s.dry_run, s.ok_count, s.node_count, s.nodes) }
		} else {
			end = { kind: "end", phase: "pre", chips: chips.value, progress: null, outcome: null }
		}
		return { [START_ID]: start, [END_ID]: end }
	})
	// Ctrl/Cmd+`, the run toasts and the empty canvas's "Open the run log": Run, on the run's log.
	function openDebugger() {
		mode.value = "run"
		dataTab.value = "debugger"
		ws.reveal("right")
	}
	// DE-5: open a block where it is configured or where its results are, at any width (below 1280px the panes are
	// rails, and a click only selects). `configureRequest` tells the Build pane to show its Configure tab even when the
	// same block was already open on Info or Advanced; the decision cards (approval, prompt) sit above those tabs.
	// DE-5b: below 1280px one pane floats at a time, so opening one from a card closes the other (ws.reveal → expand);
	// Esc closes it and gives focus back to what opened it (the card or its button), recorded here.
	const configureRequest = ref(0)
	let overlayOpener: { side: PaneSide; id: string; el: HTMLElement | null } | null = null
	/** Records the block (and its focused card or button) a floating pane is opened from; nothing when docked. */
	function rememberOpener(side: PaneSide, id: string) {
		if (ws.docked.value || (ws.split.value && side === "left")) {
			overlayOpener = null
			return
		}
		const a = typeof document === "undefined" ? null : document.activeElement
		const el = a instanceof HTMLElement && a.closest(".vue-flow__node")?.getAttribute("data-id") === id ? a : null
		overlayOpener = { side, id, el }
	}
	// A pane closed or switched some other way (its X, the rail, a mode change) forgets its opener. Synchronous, so
	// an open and close within one tick is still seen; rememberOpener sets the new side before reveal moves
	// overlayOpen, so the record survives its own change.
	watch(
		() => ws.overlayOpen.value,
		s => {
			if (overlayOpener && overlayOpener.side !== s) overlayOpener = null
		},
		{ flush: "sync" }
	)
	// DE-5c: before a card's pane opens (View results, Review approval, Answer, a double-click), a card partly outside the
	// canvas (under its edge, or where the page footer used to cover it) is panned fully into view, at the same zoom, by
	// the smallest move. Its painted size when measured, else the card box; nothing for Start/End or before the pane.
	// The visible part is the canvas once that pane is open (paneCover: a docked pane leaving its rail narrows the canvas,
	// a floating one covers its side), less the canvas toolbar at its foot and anything below the window's bottom edge
	// (a short window where the builder's minimum height makes the page scroll). Computed before the pane opens, so the
	// pan and the pane's own transition run together.
	function revealCard(id: string, side: PaneSide) {
		const node = nodes.value.find(n => n.id === id)
		if (!flow || !node || typeof flow.setViewport !== "function") return
		const dims = flow.dimensions?.value
		const vp = flow.viewport?.value
		if (!dims || !vp || ws.rightState.value === "maximized") return
		const cover = paneCover({
			mode: ws.mode.value,
			side,
			state: side === "left" ? ws.leftState.value : ws.rightState.value,
			paneWidth: ws[side].effectiveWidth.value,
			canvasWidth: dims.width
		})
		if (!cover) return
		const measured = flow.findNode?.(id)?.dimensions
		const box = measured && measured.width > 0 && measured.height > 0 ? { w: measured.width, h: measured.height } : CARD_BOX
		const next = panToReveal(node.position, box, vp, dims, REVEAL_MARGIN, {
			...cover,
			bottom: Math.max(CANVAS_TOOLBAR_SAFE, belowWindow())
		})
		if (!next) return
		flow.setViewport({ x: next.x, y: next.y, zoom: vp.zoom }, { duration: reducedMotion() ? 0 : 200 })
	}
	/** How far the canvas runs past the window's bottom edge (0 when it ends inside it, or isn't laid out). */
	function belowWindow(): number {
		const el = flow?.vueFlowRef?.value
		if (!el || typeof window === "undefined") return 0
		const r = el.getBoundingClientRect()
		if (!(r.height > 0) || !(window.innerHeight > 0)) return 0
		return Math.max(0, Math.ceil(r.bottom - window.innerHeight))
	}
	function openBlockConfig(id: string) {
		if (!isTerminalId(id) && !nodes.value.some(n => n.id === id)) return
		// Start's inputs and End's outcome belong to the run: the Run pane
		if (isTerminalId(id)) {
			selectBlock(id)
			mode.value = "run"
			rememberOpener("left", id)
			ws.reveal("left")
			return
		}
		mode.value = "build"
		revealCard(id, "right")
		selectBlock(id)
		inspectorTab.value = "block"
		configureRequest.value++
		rememberOpener("right", id)
		ws.reveal("right")
	}
	// A block's decision (approval, prompt, recovery) sits in the Run pane's timeline, the one place it is answered.
	function openBlockDecision(id: string) {
		if (!nodes.value.some(n => n.id === id)) return
		mode.value = "run"
		revealCard(id, "left")
		selectBlock(id)
		rememberOpener("left", id)
		ws.reveal("left")
	}
	// "View results": the Data pane on this block's results, never a block pinned there earlier.
	function openBlockResults(id: string) {
		if (!nodes.value.some(n => n.id === id)) return
		mode.value = "run"
		revealCard(id, "right")
		selectBlock(id)
		dataPinnedId.value = null
		dataTab.value = "results"
		rememberOpener("right", id)
		ws.reveal("right")
	}
	// DE-5b: Esc closes the floating pane. When focus was in it (or nowhere), it goes back to the opener: the card's
	// button, else the card, else the pane's rail icon. Focus already elsewhere on the canvas stays where it is. When the
	// pane has since moved to another block (a click on another card while it stayed open), focus goes to that block's
	// card instead: the block the analyst was working on.
	function closeOverlayByEscape() {
		const side = ws.overlayOpen.value
		if (!side) return
		const a = document.activeElement
		const lost = !a || a === document.body || !!a.closest(".rb-pane-float")
		const rec = overlayOpener?.side === side ? overlayOpener : null
		overlayOpener = null
		const current = selectedId.value
		const moved = rec && current && current !== rec.id ? current : null
		ws.collapse(side)
		if (!lost) return
		nextTick(() => {
			const el = !moved && rec?.el?.isConnected ? rec.el : null
			const card = (moved ? nodeElement(moved) : null) ?? (rec ? nodeElement(rec.id) : null)
			const target = el ?? card ?? (bodyRef.value ?? document).querySelector<HTMLElement>(`.rb-rail-${side} .rb-rail-icon`)
			target?.focus({ preventScroll: true })
		})
	}
	// A double-click on a block (or Start / End) opens its Configure tab: the way to configure on a laptop. The event
	// stops here: Start and End aren't draggable, so Vue Flow gives them no `nopan` class and the dblclick would
	// otherwise reach the zoom pane and zoom the canvas about 2x around the pointer as the pane opens. Vue Flow calls
	// this synchronously from the node wrapper's own dblclick listener, so stopping it here keeps it off the pane.
	function onNodeDoubleClick({ event, node }: { event?: Event; node: { id: string } }) {
		event?.stopPropagation()
		// Run reads: a block opens on its result. Build edits: on its settings.
		if (mode.value === "run" && !isTerminalId(node.id)) openBlockResults(node.id)
		else openBlockConfig(node.id)
	}
	function addFirstBlock() {
		apps.showEditor()
		mode.value = "build"
		selectedId.value = null
		ws.reveal("left")
	}

	onBeforeMount(() => {
		// the alert first: the library is listed for it (its suggestions). RB-3: only a positive whole number is an
		// alert id; a failed load says why and leaves no alert behind (prefillFromAlert resets the id).
		const raw = route.query.alert
		const rawText = typeof raw === "string" ? raw.trim() : ""
		const alertId = /^\d+$/.test(rawText) ? Number(rawText) : 0
		const valid = Number.isSafeInteger(alertId) && alertId > 0
		if (valid) launchedAlertId.value = alertId
		// every catalogue answer at once; a slow one (CoPilot Actions) never holds the others back
		cat.loadAll()
		if (valid) {
			void prefillFromAlert(alertId)
		} else if (raw != null && raw !== "") {
			message.error("The link's alert id isn't a valid alert number")
			syncAlertQuery()
		}
	})

	// --- D19: keyboard shortcuts, undo / redo and copy / paste ------------------------------------------
	// Placed here, after every overlay ref (libraryOpen, criticalConfirm, settingsOpen, saveAsOpen, blockMenu)
	// is declared, so the central handler reads them without a use-before-define. The new helpers are hoisted
	// function declarations so the earlier paths (onKeydown, doClearAll, openRun, editAsNewPlaybook, loadPlaybook)
	// can call them, matching the proven onDebuggerShortcut → openDebugger pattern.
	const shortcutSheetOpen = ref(false)
	// On while an undo/redo or a reset rebuilds the canvas, so that rebuild is not itself recorded as history.
	let suppressHistory = false
	// Set by an add, a delete or a paste: the next recorded change is an undo step of its own, never merged
	// with an edit made just before or after it.
	let discreteNext = false
	// The canvas a copy came from: regenerated on every load / clear / run opened (resetHistory), so a paste
	// keeps a reference to an uncopied block only within the canvas it was copied from.
	let canvasToken = nanoid(10)
	// The last pointer position (window coordinates), so a paste lands at the cursor.
	const lastPointer = ref<{ x: number; y: number } | null>(null)
	// The undo/redo buffer (100 snapshots deep; typing/drag bursts coalesced inside history.ts).
	const editHistory = createHistory({ limit: 100 })
	// A structural key of the canvas (positions, bindings, for-each, names, notes, edges and direction — never a
	// block's live result, so run-polling never records history). Its string is what the buffer stores.
	const historyKey = computed(() => snapshotKey(cloneGraph(nodes.value, edges.value, layoutDirection.value)))
	watch(historyKey, k => {
		const discrete = discreteNext
		discreteNext = false
		if (suppressHistory) return
		editHistory.record(k, Date.now(), discrete)
		// DE-2: a real edit disarms a pending load check, so the resolver never moves blocks the analyst placed.
		loadPass = null
	})
	// Keep Vue Flow's selection on the block the builder shows as selected when code moves it (an add, a paste,
	// arrow navigation, Go to, an undo), so Delete and Ctrl+C never act on a block selected earlier and now
	// out of sight. A click or Ctrl/Cmd-click already selected it in Vue Flow, so a multi-selection holding it is kept.
	watch(
		selectedId,
		id => {
			if (!flow) return
			const sel = flow.getSelectedNodes.value
			if (id && sel.some(n => n.id === id)) return
			if (sel.length) flow.removeSelectedNodes(sel)
			const gn = id ? flow.findNode(id) : undefined
			if (gn) flow.addSelectedNodes([gn])
		},
		{ flush: "post" }
	)
	// A copied block can carry one customer's hostnames, IOCs and command text: the clipboard is the copying
	// analyst's alone, and it is forgotten at logout so the next analyst on this browser never pastes it.
	if (!clipboardLogoutHooked.has(authStore)) {
		clipboardLogoutHooked.add(authStore)
		authStore.$onAction(({ name, store }) => {
			if (name === "setLogout") clearClipboard(store.userName)
		}, true)
	}

	/** Re-seed the undo buffer to the current canvas (a load / clear): the next edit starts a fresh undo step. */
	function resetHistory() {
		suppressHistory = true
		canvasToken = nanoid(10)
		// RB-38: every canvas replace goes through here, so a save still in flight never lands on the new canvas
		canvasGen++
		nextTick(() => {
			editHistory.reset(historyKey.value)
			suppressHistory = false
		})
	}
	/** Apply a recorded snapshot key: rebuild the blocks and edges, re-merging each block's live result by id. */
	function applySnapshot(key: string | null) {
		if (key === null) return
		let snap: ReturnType<typeof cloneGraph>
		try {
			snap = JSON.parse(key)
		} catch {
			return
		}
		suppressHistory = true
		const prevResults = new Map(nodes.value.map(n => [n.id, n.data.result]))
		const restored = restoreGraph(snap, defByType.value)
		nodes.value = restored.nodes.map(
			rn =>
				({
					id: rn.id,
					type: "playbook",
					position: { x: rn.position.x, y: rn.position.y },
					data: {
						def: rn.data.def,
						bindings: rn.data.bindings,
						result: prevResults.get(rn.id) ?? null,
						params: rn.data.params,
						foreach: rn.data.foreach,
						name: rn.data.name,
						nameCustom: rn.data.nameCustom,
						notes: rn.data.notes
					}
				}) as FlowNode
		)
		let directionChanged = false
		if ((snap.direction === "LR" || snap.direction === "TB") && snap.direction !== layoutDirection.value) {
			layoutDirection.value = snap.direction
			directionChanged = true
		}
		edges.value = restored.edges.map(e => brandEdge({ id: nanoid(6), source: e.source, target: e.target, branch: e.branch ?? undefined }))
		relayoutTerminals()
		selectedId.value = null
		nextTick(() => {
			suppressHistory = false
			// The cards moved their handles for the new direction: Vue Flow keeps the old handle bounds (as in
			// setDirection) until it re-measures, so the edges would route to where the handles were.
			if (directionChanged) flow?.updateNodeInternals?.()
			// DE-2: an undo can bring back positions that overlap today's cards (a run view resolves them again).
			requestResolve()
		})
	}
	function undo() {
		applySnapshot(editHistory.undo())
	}
	function redo() {
		applySnapshot(editHistory.redo())
	}

	// --- DE-2: measured cards never overlap ----------------------------------------------------------------
	// After nodes are measured (nodes-initialized, a run opened, a template or playbook loaded, a run poll that
	// changes a card's size), one pass per animation frame tests every block's measured rectangle (the largest
	// seen) plus OVERLAP_MARGIN, re-places Start / End by their own sizes, and in the modes resolveMode allows
	// pushes overlapping cards apart, push-only along the graph direction (overlap.ts spreadMeasured), then fits.
	// Who it may move, and what that means for the playbook:
	// - a run on the canvas, a template load or a pristine template ("view"): never dirty, never an undo step,
	//   no toast; the run's results are what grew the cards, the layout the analyst made is unchanged.
	// - a clean saved playbook whose stored layout overlaps today's measured cards ("saved", once, at load): the
	//   cards move, the playbook is left dirty and a toast says how many moved; Save keeps the fix. A saved
	//   playbook whose cards don't overlap is never moved.
	// - plain editing ("none"): no block ever moves; only Start / End are re-placed.
	// A run on the canvas outranks an armed "saved" check (a launch also disarms it): result growth is always a view
	// correction, never a stored-layout fix. Sizes are trusted only once measured on this canvas: after every reset
	// the settle measurement re-measures every card (at full size, even in overview), so neither a previous canvas's
	// sizes left on reused node ids nor an overview zoom ever decides whether a saved playbook moves.
	// No resolver move is an undo step (editHistory.replaceCurrent): undoing into an overlap would only be resolved
	// again. Passes are coalesced to one per frame, wait for a drag to end, and are capped per burst.

	/** requestAnimationFrame where there is one, else a 16ms timer. */
	function frame(cb: () => void): number {
		if (typeof requestAnimationFrame === "function") return requestAnimationFrame(cb)
		return window.setTimeout(cb, 16)
	}
	// The same test frame() made: an animation-frame id is never handed to clearTimeout (another timer's id).
	function cancelFrame(id: number) {
		if (typeof requestAnimationFrame === "function") {
			if (typeof cancelAnimationFrame === "function") cancelAnimationFrame(id)
		} else {
			window.clearTimeout(id)
		}
	}
	/**
	 * Fold Vue Flow's current `dimensions` into the memo, for ids that reported a size since the last reset only
	 * (a reused id's stored size is another canvas's until then); nothing is read before the settle measurement.
	 */
	function refreshMemo(): Map<string, Box> {
		if (settling) return boxMemo
		const full = canvasZoom.value >= COMPACT_ZOOM
		for (const n of flow?.nodes?.value ?? []) {
			if (!seenSinceReset.has(n.id)) continue
			const w = n.dimensions?.width ?? 0
			const h = n.dimensions?.height ?? 0
			if (w > 0 && h > 0) {
				mergeBoxes(boxMemo, [[n.id, { w, h }]])
				if (full) fullMeasured.add(n.id)
			}
		}
		return boxMemo
	}
	/**
	 * The size a terminal is centred by: the one it has now. Its pill is the same at every zoom, but shrinks when a run's
	 * count gives way to its outcome, and the memo keeps the largest.
	 */
	function terminalSize(id: string): Box | undefined {
		const d = seenSinceReset.has(id) && !settling ? flow?.findNode?.(id)?.dimensions : null
		return d && d.width > 0 && d.height > 0 ? { w: d.width, h: d.height } : boxMemo.get(id)
	}
	/** Forget every measurement (a new canvas, or a run's results cleared) and re-measure once the new cards render. */
	function resetMeasurements() {
		boxMemo.clear()
		fullMeasured.clear()
		seenSinceReset.clear()
		passesInBurst = 0
		capRefused = false
		if (burstTimer) {
			clearTimeout(burstTimer)
			burstTimer = null
		}
		settling = true
		const gen = ++measureGen
		// A frame, not a tick: the nodes write that follows a reset (or precedes it) is rendered by then.
		frame(() => void settleMeasurements(gen))
	}
	/**
	 * The settle measurement after a reset: Vue Flow re-measures every card and terminal from the DOM
	 * (updateNodeInternals forces a `dimensions` change for each, even a size unchanged since another canvas), at
	 * full size even in overview (the cards lay out for zoom 1 inside this frame's microtasks, never painted), so a
	 * saved playbook's load check is judged on its real sizes at once. The handles are then read again at the size the
	 * cards paint, the memo grows again and a pass runs.
	 */
	async function settleMeasurements(gen: number) {
		if (gen !== measureGen) return
		const store = flow
		const ids = flowNodes.value.map(n => n.id)
		if (store && ids.length) {
			const overview = canvasZoom.value < COMPACT_ZOOM
			if (overview) {
				measuringFull.value = true
				await nextTick()
			}
			if (gen === measureGen) store.updateNodeInternals?.(ids)
			if (overview) {
				measuringFull.value = false
				await nextTick()
			}
			if (gen !== measureGen) return
			settling = false
			// That measure also left Vue Flow the handles where the full-size cards had them, and the cards are back to the
			// size they paint: no resize is reported (nothing painted changed), so the connections would end off the cards
			// until the next zoom. Settled first, so these smaller sizes never replace the memo's real ones.
			if (overview) store.updateNodeInternals?.(ids)
		}
		if (gen !== measureGen) return
		settling = false
		requestResolve()
	}
	/** Ask for one resolver pass on the next frame (several asks in one frame are one pass). */
	function requestResolve() {
		if (resolveFrame === null) resolveFrame = frame(runResolvePass)
	}
	/** Vue Flow's @nodes-change: feed every measured size to the memo and ask for a pass. */
	function onNodesChange(changes: NodeChange[]) {
		let sized = false
		const full = measuringFull.value || canvasZoom.value >= COMPACT_ZOOM
		for (const c of changes) {
			if (c.type !== "dimensions") continue
			sized = true
			const w = c.dimensions?.width ?? 0
			const h = c.dimensions?.height ?? 0
			if (w > 0 && h > 0) {
				seenSinceReset.add(c.id)
				if (settling) {
					// Until the settle measurement the latest size is the truth (never the largest of two canvases).
					boxMemo.set(c.id, { w, h })
					if (full) fullMeasured.add(c.id)
					else fullMeasured.delete(c.id)
				} else {
					mergeBoxes(boxMemo, [[c.id, { w, h }]])
					if (full) fullMeasured.add(c.id)
				}
			}
		}
		// Any size event asks for a pass, even one that grew nothing: the terminals may need re-placing.
		if (sized) requestResolve()
	}
	/**
	 * Fit once Vue Flow's store holds the positions just written (it syncs the nodes on the next flush). A load's fit
	 * still pending keeps its readable floor; a refit of the view the last fit left repeats that fit's kind, so a
	 * toolbar Fit is never turned into a zoom-to-60% by a later layout correction.
	 */
	function fitAfterSync() {
		if (!pendingFit) fitReadable = lastFitReadable
		pendingFit = true
		nextTick(() => fitNow())
	}
	function runResolvePass() {
		resolveFrame = null
		if (!nodes.value.length) {
			relayoutTerminals()
			return
		}
		// A rebuild (undo, a load) is in flight: look again on the next frame.
		if (suppressHistory) {
			requestResolve()
			return
		}
		// The settle measurement asks for a pass when it is done.
		if (settling) return
		if (flow?.nodes?.value?.some(n => n.dragging)) {
			resolveWanted = true
			return
		}
		refreshMemo()
		// Wait until every block has a size: more dimension events are coming.
		if (!nodes.value.every(n => boxMemo.has(n.id))) return
		relayoutTerminals()
		if (passesInBurst >= MAX_RESOLVE_PASSES) {
			capRefused = true
			return
		}
		const allFull = nodes.value.every(n => fullMeasured.has(n.id))
		const mode = resolveMode({
			loadPass,
			runOnCanvas: runNodes.value.length > 0 || !!replayRunId.value,
			kind: loadedKind.value,
			dirty: isDirty.value
		})
		let moved = false
		// A saved playbook is judged once, on its real (full-size) measurements, which the settle measurement
		// takes even in overview. Should a card still lack one (it could not be measured), the check is dropped
		// rather than left armed: a stored layout never jumps long after its load.
		if (mode === "saved" && !allFull) {
			loadPass = null
		} else if (mode !== "none") {
			const rects = nodes.value.flatMap(n => {
				const box = boxMemo.get(n.id)
				return box ? [{ id: n.id, x: n.position.x, y: n.position.y, w: box.w, h: box.h }] : []
			})
			const out = spreadMeasured(rects, { direction: layoutDirection.value, margin: OVERLAP_MARGIN })
			if (out.moved.length) {
				moved = true
				applyResolved(out.positions, out.moved.length, mode)
				passesInBurst++
				if (burstTimer) clearTimeout(burstTimer)
				burstTimer = setTimeout(() => {
					passesInBurst = 0
					burstTimer = null
					if (capRefused) {
						capRefused = false
						requestResolve()
					}
				}, 1000)
			}
		}
		if (loadPass && allFull) loadPass = null
		if (moved) {
			// The fit waits for Vue Flow to hold the moved positions, and refits a moved layout only while the view is
			// still where the last fit left it: a poll never moves a view the analyst panned.
			if (pendingFit || sameViewport(flow?.viewport?.value, lastFit)) fitAfterSync()
		} else if (pendingFit) {
			fitNow()
		}
	}
	/** Move the resolved cards as a layout correction, never an edit (see the block comment above). */
	function applyResolved(positions: Map<string, { x: number; y: number }>, count: number, mode: "saved" | "view") {
		const wasClean = !isDirty.value
		suppressHistory = true
		nodes.value = nodes.value.map(n => {
			const p = positions.get(n.id)
			return p && (p.x !== n.position.x || p.y !== n.position.y) ? { ...n, position: { x: p.x, y: p.y } } : n
		})
		relayoutTerminals()
		if (!reducedMotion()) {
			animating.value = true
			setTimeout(() => (animating.value = false), 220)
		}
		nextTick(() => {
			editHistory.replaceCurrent(historyKey.value)
			suppressHistory = false
			// RB-15: a layout correction keeps the load's dropped list
			if (mode === "view" && wasClean) markClean(droppedOnLoad.value, detachedOnLoad.value)
		})
		if (mode === "saved") {
			// The stored layout no longer fits today's cards: the playbook is left dirty so Save keeps the fix.
			message.info(`Moved ${count} block${count === 1 ? "" : "s"} so none overlap; save to keep the new layout`)
			loadPass = null
		}
	}
	onBeforeUnmount(() => {
		if (resolveFrame !== null) cancelFrame(resolveFrame)
		resolveFrame = null
		if (burstTimer) clearTimeout(burstTimer)
		// A settle measurement still queued finds a newer generation and does nothing.
		measureGen++
	})

	/** The blocks a copy or delete acts on: a Vue Flow multi-select holding the shown selection, else the shown one. */
	function selectedNodeIds(): string[] {
		const flowSelected = flow ? flow.getSelectedNodes.value.map(n => n.id) : []
		return effectiveSelection(flowSelected, selectedId.value, isTerminalId)
	}
	/** PB-11: the selected connections Vue Flow holds that are real edges (never the Start/End spine or a data link). */
	function selectedEdgeIds(): string[] {
		const flowSelected = flow ? flow.getSelectedEdges.value.map(e => e.id) : []
		const real = new Set(edges.value.map(e => e.id))
		return flowSelected.filter(id => real.has(id))
	}
	/** PB-11: remove connections only, as one undo step. */
	function removeEdges(ids: readonly string[]) {
		const set = new Set(ids)
		if (!edges.value.some(e => set.has(e.id))) return
		discreteNext = true
		edges.value = edges.value.filter(e => !set.has(e.id))
	}
	/** Remove several blocks in ONE reactive mutation (one nodes write, one edges write), so undo restores them together. */
	// D36: every NodeRef / for-each a surviving block held to a removed one is cleared in the same write
	// (graphOps.removeBlocks), and a toast names each input to bind again; one Ctrl+Z restores it all.
	// PB-11: `edgeIds` (selected connections removed with them) go in the same edges write.
	function removeNodes(ids: string[], edgeIds: readonly string[] = []) {
		if (!ids.length) return
		const set = new Set(ids)
		const removedCount = nodes.value.filter(n => set.has(n.id)).length
		if (!removedCount) return
		const { nodes: kept, cleared } = removeBlocks(
			nodes.value,
			set,
			id => blockRef(id),
			(n, key) => (n.data.def.inputs || []).find(i => i.name === key)?.label || key
		)
		discreteNext = true
		nodes.value = kept
		const dropEdges = new Set(edgeIds)
		edges.value = edges.value.filter(e => !set.has(e.source) && !set.has(e.target) && !dropEdges.has(e.id))
		if (selectedId.value && set.has(selectedId.value)) selectedId.value = null
		const toast = clearedToast(removedCount, cleared)
		if (toast) message.info(toast, { duration: 8000, closable: true })
	}
	/** Copy the selected blocks (with their internal edges and bindings) to the builder clipboard. False when nothing is selected. */
	function copySelection(): boolean {
		const ids = selectedNodeIds()
		if (!ids.length) return false
		const clip = buildClipboard(
			nodes.value.map(n => ({
				id: n.id,
				type: n.data.def.type,
				position: n.position,
				bindings: n.data.bindings,
				foreach: n.data.foreach ?? null,
				params: n.data.params ?? {},
				name: n.data.name ?? null,
				notes: n.data.notes ?? null
			})),
			edges.value.map(e => ({ source: e.source, target: e.target, branch: e.branch ?? null })),
			ids,
			canvasToken
		)
		setClipboard(clip, authStore.userName)
		message.success(`Copied ${ids.length} block${ids.length === 1 ? "" : "s"}`)
		return true
	}
	/** Where a paste lands: the cursor in flow coordinates when it is over the canvas, else the canvas centre. */
	function pastePoint(): { x: number; y: number } {
		const p = lastPointer.value
		const canvasEl = typeof document === "undefined" ? null : document.querySelector(".rb-canvas")
		const rect = canvasEl?.getBoundingClientRect()
		const overCanvas = !!p && !!rect && p.x >= rect.left && p.x <= rect.right && p.y >= rect.top && p.y <= rect.bottom
		if (p && overCanvas && flow) {
			const f = flow.screenToFlowCoordinate({ x: p.x, y: p.y })
			if (f) return { x: Math.round(f.x), y: Math.round(f.y) }
		}
		if (flow) {
			const vp = flow.viewport.value
			const dims = flow.dimensions.value
			const zoom = vp.zoom || 1
			return { x: Math.round((dims.width / 2 - vp.x) / zoom), y: Math.round((dims.height / 2 - vp.y) / zoom) }
		}
		return { x: 80, y: 60 }
	}
	/** Paste the clipboard: fresh ids, remapped bindings, renumbered names, placed at the cursor. False when there is nothing to paste. */
	function pasteClipboard(): boolean {
		const stored = getClipboard(authStore.userName)
		if (!stored || !stored.nodes.length) return false
		const defs = defByType.value
		// Blocks whose type is no longer offered are left out BEFORE the remap, so a binding to one of them is
		// cleared and counted like any other reference to an uncopied block (never left pointing at nothing).
		const clip = { ...stored, nodes: stored.nodes.filter(n => !!own(defs, n.type)) }
		if (!clip.nodes.length) {
			message.warning("The copied blocks are no longer offered")
			return true
		}
		const at = freeSpot(pastePoint(), occupiedSpots(), CARD_BOX)
		const existingIds = new Set(nodes.value.map(n => n.id))
		const result = remapClipboard(clip, { existingIds, newId: () => nanoid(6), taken: namesTaken(nodes.value), at, canvas: canvasToken })
		const added: FlowNode[] = []
		for (const rn of result.nodes) {
			const def = own(defs, rn.type)
			if (!def) continue
			added.push({
				id: rn.id,
				type: "playbook",
				position: rn.position,
				data: { def, bindings: rn.bindings, result: null, params: rn.params, foreach: rn.foreach, name: rn.name, nameCustom: false, notes: rn.notes ?? undefined }
			} as FlowNode)
		}
		if (!added.length) return true
		discreteNext = true
		nodes.value = [...nodes.value, ...added]
		const addedIds = new Set(added.map(a => a.id))
		const newEdges = result.edges
			.filter(e => addedIds.has(e.source) && addedIds.has(e.target))
			.map(e => brandEdge({ id: nanoid(6), source: e.source, target: e.target, branch: e.branch ?? undefined }))
		edges.value = [...edges.value, ...newEdges]
		relayoutTerminals()
		selectedId.value = added[0].id
		const pasted = `Pasted ${added.length} block${added.length === 1 ? "" : "s"}`
		if (result.cleared > 0) {
			const n = result.cleared
			const inputs = result.clearedInputs.map(c => `${c.block} · ${c.input}`).join(", ")
			message.info(`${pasted}; ${n} reference${n === 1 ? "" : "s"} to an uncopied block ${n === 1 ? "was" : "were"} cleared. Bind again: ${inputs}`)
		} else {
			message.success(pasted)
		}
		nextTick(() => revealBlock(added[0].id))
		if (added.some(n => n.data.def.type === "velociraptor_collect")) loadCatalog()
		if (added.some(n => n.data.def.type === "copilot_action")) loadActions()
		if (added.some(n => n.data.def.type === "subplaybook")) loadPlaybookOptions()
		return true
	}
	/** Add a block of a type directly (a Utility/Filter/Decision/Format/Prompt digit), chained after the selection. */
	function addTypeBlock(type: string) {
		const entry = cat.model.value.byKey.get(`node:${type}`)
		if (!entry) {
			message.warning("This block type is no longer offered")
			return
		}
		discreteNext = true
		const id = addEntry(entry)
		if (id) selectedId.value = id
	}
	/** A block-menu digit: a picker (Action/Playbook) opens the Add browser; a direct type drops a block. */
	function addBlockByMenuKey(key: string) {
		const row = BLOCK_MENU_ROWS.find(r => r.key === key)
		if (!row) return
		if (row.kind === "picker") {
			// focusAppsSearch anchors the chosen action after the selected block, as the "+" menu's Action row does.
			focusAppsSearch()
			return
		}
		if (row.kind === "submenu") {
			const child = (row.children || [])[0]
			if (child?.nodeType) addTypeBlock(child.nodeType)
			return
		}
		if (row.kind === "type" && row.nodeType) addTypeBlock(row.nodeType)
	}
	/** The canvas element of a block, for keyboard focus (null when it isn't rendered). */
	function nodeElement(id: string): HTMLElement | null {
		if (typeof document === "undefined") return null
		const sel = typeof CSS !== "undefined" && CSS.escape ? CSS.escape(id) : id.replace(/["\\]/g, "\\$&")
		return document.querySelector<HTMLElement>(`.vue-flow__node[data-id="${sel}"]`)
	}
	/** Move the selection to the next / previous block in run order and centre it (and keyboard focus with it). */
	function navBlock(dir: 1 | -1) {
		const order = runOrderIds.value
		if (!order.length) return
		const cur = selectedId.value
		let i = cur ? order.indexOf(cur) : -1
		if (i === -1) i = dir > 0 ? -1 : order.length
		const next = order[Math.min(order.length - 1, Math.max(0, i + dir))]
		if (!next) return
		// Keyboard focus follows when it was on a block, so the next Enter configures the block now shown.
		const focusFollows = !!(document.activeElement as HTMLElement | null)?.classList?.contains("vue-flow__node")
		goToBlock(next)
		if (focusFollows) nextTick(() => nodeElement(next)?.focus({ preventScroll: true }))
	}
	/**
	 * Show the Build pane's Add view and focus the Apps & Actions search. The Add view exists only while no block
	 * is selected, so the selection is cleared first, and the chosen action is anchored after the block that was
	 * selected (as the "+" menu's Action row does). Two ticks: the pane may first have to expand from its rail.
	 */
	function focusAppsSearch() {
		const anchor = selectedId.value && !isTerminalId(selectedId.value) ? selectedId.value : null
		addAfterCtx.value = anchor ? { source: anchor } : null
		selectedId.value = null
		mode.value = "build"
		ws.reveal("left")
		nextTick(() =>
			nextTick(() => {
				if (typeof document === "undefined") return
				document.querySelector<HTMLInputElement>(".rb-apps-head input")?.focus()
			})
		)
	}
	/** Enter: configure the selected block (the focused block's, when a block has keyboard focus) and focus its first field. */
	function enterConfig(el: Element | null) {
		const focusedId = (el as HTMLElement | null)?.classList?.contains("vue-flow__node") ? el?.getAttribute("data-id") : null
		// RB-40: Enter on a focused Start or End configures nothing (never another block selected earlier)
		if (focusedId && isTerminalId(focusedId)) return
		if (focusedId && nodes.value.some(n => n.id === focusedId)) selectedId.value = focusedId
		if (!selectedId.value) return
		if (mode.value === "run") {
			if (!isTerminalId(selectedId.value)) openBlockResults(selectedId.value)
			return
		}
		inspectorTab.value = "block"
		ws.reveal("right")
		nextTick(() =>
			nextTick(() => {
				if (typeof document === "undefined") return
				const pane = document.querySelector(".rb-build-config")
				const field = pane?.querySelector<HTMLElement>("input:not([type=hidden]):not([disabled]), textarea:not([disabled]), select:not([disabled]), [contenteditable=\"true\"]")
				const target = field ?? pane?.querySelector<HTMLElement>("button:not([disabled]), [tabindex]:not([tabindex=\"-1\"])")
				target?.focus()
			})
		)
	}
	function zoomCanvasIn() {
		flow?.zoomIn?.({ duration: 150 })
	}
	function zoomCanvasOut() {
		flow?.zoomOut?.({ duration: 150 })
	}
	/** The toolbar's Fit and Shift+1: every block, inside the visible canvas (no readable floor: Fit shows them all). */
	function fitCanvas() {
		pendingFit = true
		fitReadable = false
		fitNow(true)
	}
	function onPointerMove(e: MouseEvent) {
		lastPointer.value = { x: e.clientX, y: e.clientY }
	}
	// The one central shortcut handler, on the window's CAPTURE phase so arrow keys and Enter are decided here
	// before Vue Flow's node handler would also nudge the focused block. Inert while a field is focused or an
	// overlay is open; `claims` decides where each intent applies (copy and paste never take a key while text
	// is selected, Enter never takes a focused button's), and only a key actually acted on is preventDefaulted.
	function onShortcut(e: KeyboardEvent) {
		if (editorCovered.value || e.isComposing) return
		if (settingsOpen.value || saveAsOpen.value || libraryOpen.value || !!criticalConfirm.value || !!blockMenu.value || shortcutSheetOpen.value) return
		const el = document.activeElement
		const intent = resolveShortcut(e)
		if (!intent) return
		const selection = typeof window === "undefined" ? null : window.getSelection?.()
		const textSelected = !!selection && !selection.isCollapsed && selection.toString().length > 0
		if (!claims(intent.id, focusKind(el, document.body), textSelected)) return
		// a held key never adds, pastes or launches over and over
		if (e.repeat && (intent.id === "add-block" || intent.id === "paste" || intent.id === "dry-run" || intent.id === "arrange")) {
			e.preventDefault()
			return
		}
		// RB-41: under a sheet or the maximized Data pane, nothing edits the hidden canvas (stepping the Data pane still works)
		if ((canvasCovered.value || canvasReadOnly.value) && CANVAS_EDIT_SHORTCUTS.has(intent.id)) return
		let handled = true
		switch (intent.id) {
			case "add-block":
				if (intent.blockKey) addBlockByMenuKey(intent.blockKey)
				break
			case "no-code":
				message.info("There is no code block in CoPilot")
				break
			case "copy":
				handled = copySelection()
				break
			case "paste":
				handled = pasteClipboard()
				break
			case "undo":
				undo()
				break
			case "redo":
				redo()
				break
			case "arrange":
				autoArrange()
				break
			case "fit":
				fitCanvas()
				break
			case "zoom-in":
				zoomCanvasIn()
				break
			case "zoom-out":
				zoomCanvasOut()
				break
			case "apps-search":
				// the catalogue is Build's: the shortcut does nothing while a run is read
				if (canvasReadOnly.value) handled = false
				else focusAppsSearch()
				break
			case "nav-next":
				navBlock(1)
				break
			case "nav-prev":
				navBlock(-1)
				break
			case "enter-config":
				enterConfig(el)
				break
			case "dry-run":
				// the Dry run button's own guard: never over a run in flight (which would drop it from view), never empty
				if (nodes.value.length && !running.value) launch(true)
				break
			case "shortcut-sheet":
				shortcutSheetOpen.value = true
				break
		}
		if (!handled) return
		e.preventDefault()
		// Arrow keys and Enter stop here: Vue Flow's node handler would also move or re-select the focused block.
		if (intent.id === "nav-next" || intent.id === "nav-prev" || intent.id === "enter-config") e.stopPropagation()
	}
	// Seed the buffer to the empty canvas, then watch for edits.
	editHistory.reset(historyKey.value)
	onMounted(() => {
		window.addEventListener("keydown", onShortcut, { capture: true })
		window.addEventListener("mousemove", onPointerMove, { passive: true })
	})
	onBeforeUnmount(() => {
		window.removeEventListener("keydown", onShortcut, { capture: true })
		window.removeEventListener("mousemove", onPointerMove)
	})

	// The empty canvas is the first clean baseline, so any edit flips the dirty flag at once.
	markClean()

	return {
		// catalogue + entities
		ENTITY_TYPES,
		cat,
		simulateMode,
		nodeTypes,
		entities,
		candidates,
		candidatesFor,
		customerCode,
		customerLocked,
		// RB-3
		alertLoading,
		alertLoadingId,
		clearAlert,
		alertSummary,
		alertCollectors,
		loadedName,
		// D18: playbook identity, dirty flag, issues and the save/settings surfaces
		loadedId,
		loadedKind,
		pbName,
		pbDescription,
		pbTags,
		pbScope,
		pbStoredScope,
		pbUsedBy,
		defaultSaveScope,
		canDeletePlaybook,
		saveAsScope,
		isAdmin,
		canUpdateInPlace,
		scopeOptions,
		runCustomerOptions,
		loadScopeCustomers,
		reloadScopeCustomers,
		scopeCustomersLoading,
		scopeCustomersLoaded,
		pbCreatedBy,
		pbUpdatedAt,
		sourceLabelText,
		isSavedPlaybook,
		isDirty,
		issues,
		issueCount,
		settingsOpen,
		saveAsOpen,
		saveOrSaveAs,
		saveInPlace,
		saveAsCopy,
		openSaveAs,
		exportJson,
		selectIssueBlock,
		launchGuarded,
		// D22: server validation issues on the canvas (one surface with D18's)
		issuesOpen,
		validating,
		validateNow,
		revalidate,
		issueCheckedClean,
		issueCheckPartial,
		issueCheckedElsewhere,
		issueMarks,
		// canvas
		nodes,
		edges,
		selectedId,
		selectedNode,
		nodeLabels,
		typeLabels,
		playbookNames,
		blockRef,
		blockNameError,
		setBlockName,
		useAutoName,
		setBlockNotes,
		BLOCK_NOTES_MAX,
		addAfterLabel,
		appsView,
		approvalsView,
		editorCovered,
		canvasCovered,
		approvalsQueue,
		apps,
		onPaneReady,
		fitCanvas,
		onNodesInitialized,
		onNodesChange,
		onNodeClick,
		onNodeDoubleClick,
		openBlockConfig,
		openBlockResults,
		configureRequest,
		onConnect,
		isValidConnection,
		onConnectStart,
		onConnectEnd,
		// D11: the block menu, edge actions and the picker add-anchor
		blockMenu,
		blockMenuItems,
		openBlockMenu,
		closeBlockMenu,
		chooseBlock,
		removeEdgeById,
		openEdgeMenu,
		addAfterCtx,
		clearAddAfter,
		dropDepth,
		onCanvasDragEnter,
		onCanvasDragLeave,
		onCanvasDragOver,
		onCanvasDrop,
		addEntry,
		addFromApps,
		useDatastoreKey,
		revealBlock,
		removeNode,
		duplicateNode,
		clearAll,
		// D10: the Start / End anchors and the left pane's view
		flowNodes,
		flowEdges,
		edgeRunStates,
		leftView,
		terminalViews,
		addFirstBlock,
		START_ID,
		END_ID,
		// D12: auto-arrange, flow direction, data links, the live zoom and Go to block
		layoutDirection,
		setDirection,
		dataLinksVisible,
		toggleDataLinks,
		canvasZoom,
		cardZoom,
		animating,
		pulseId,
		blockList,
		autoArrange,
		goToBlock,
		// workspace + top bar
		ws,
		banners,
		chips,
		runProgress,
		runOrderIds,
		// bindings + inputs
		bindingOptions,
		bindingText,
		bindingSelectValue,
		onBindSelect,
		isItemRef,
		itemRefPath,
		setItemRefPath,
		isNodeRef,
		nodeRefPath,
		setNodeRefPath,
		setNodeRefOptional,
		setNodeRefDefault,
		clearNodeRefOptional,
		nodeRefTargetFields,
		datapathOptions,
		datapathSelectValue,
		onDatapathSelect,
		literalValue,
		setLiteral,
		outgoingEdges,
		edgeTargetLabel,
		setEdgeBranch,
		EDGE_BRANCH_OPTIONS,
		// for-each
		foreachNodeOptions,
		setForeachNode,
		setForeachPath,
		foreachText,
		// velociraptor collect
		catalogOsFilter,
		artifactOsOptions,
		catalogLoading,
		artifactSelectOptions,
		isVeloArtifactInput,
		isVeloParamsInput,
		currentArtifact,
		selectedArtifactParams,
		onSelectArtifact,
		paramValue,
		setParam,
		// copilot actions
		actionTechFilter,
		actionTechOptions,
		actionCatalog,
		actionCatalogLoading,
		actionsUnavailableText,
		actionSelectOptions,
		isCopilotActionInput,
		isCopilotActionParamsInput,
		currentAction,
		selectedActionDesc,
		selectedActionParams,
		onSelectAction,
		setActionParam,
		// sub-playbook
		playbookOptionsLoading,
		isSubplaybookInput,
		currentSubplaybook,
		onSelectSubplaybook,
		subplaybookOptions,
		subplaybookLabel,
		// launch + run
		running,
		runId,
		runNodes,
		runStatus,
		runAlertId,
		launch,
		launchedAlertId,
		// D17: the Debugger log, reopened-run replay, Test-against-alert and the two-way block sync
		runLog,
		lastPollAt,
		replayRunId,
		replayFrom,
		replayWiring,
		editAsNewPlaybook,
		// RB-30: a load waiting on the block library (the canvas says so)
		blockLibraryLoading,
		testAgainstAlert,
		selectLogBlock,
		loadHistory,
		summaryState,
		summaryButton,
		summaryButtonLabel,
		summaryPostedHint,
		postingSummary,
		postSummary,
		submitSummary,
		openDebugger,
		// approvals + prompt (D27-D29: decide by the server's can_decide / can_withdraw)
		untrustedInputs,
		deciding,
		approvingId,
		respondingId,
		approveNode,
		denyNode,
		withdrawNode,
		confirmDecision,
		acknowledgeDrift,
		approvalNotice,
		onApprovalExpired,
		pollLost,
		waitRefreshing,
		waitReadFailed,
		// RB-28D: the open run can no longer be read by this analyst (its notice's lines), else null
		runUnavailableNotice,
		refreshRun,
		respondPrompt,
		promptQuestion,
		promptOptions,
		// D33/D34: cancel a run, resume an interrupted one, settle its blocks (only as the server offers)
		canCancelRun,
		cancelRun,
		selectRecoveryBlock,
		resumeRun,
		settleBlock,
		// SB-3: check a Shuffle block that may have run in Shuffle (only as the server offers), and its answer's note
		checkShuffle,
		shuffleCheckNote,
		runBlockLabel,
		// D24: a sub-playbook block's inner rows and the row its inspector is focused on
		subplaybookInner,
		innerFocusId,
		innerByBlock,
		runLabels,
		// critical-asset confirmation
		criticalConfirm,
		criticalConfirmShow,
		criticalTyped,
		criticalMatches,
		confirmCritical,
		// library
		libraryOpen,
		closeLibrary,
		pageCovered,
		libraryLoading,
		savedPlaybooks,
		templates,
		saveName,
		saving,
		librarySearch,
		filteredTemplates,
		filteredSavedPlaybooks,
		history,
		// RB-18D: the history's paging state and "Load older"
		historyState: runHistoryStore.state,
		loadOlderHistory,
		openLibrary,
		openRun,
		runViewable,
		runAge,
		loadPlaybook,
		loadUsecaseTemplate,
		deletePlaybook,
		// run inputs (the alert chip selects Start, whose Configure pane holds them)
		showRunInputs,
		openRunInputs,
		// data pane view state
		dataTab,
		dataPinnedId,
		// D19: the keyboard-shortcut sheet
		shortcutSheetOpen,
		// the two modes (Build edits, Run launches and reads) and the right pane's tab in Build
		mode,
		setMode,
		runInputsOpen,
		runExpanded,
		inspectorTab,
		canvasReadOnly,
		showPlaybookTab,
		openBlockDecision,
		undo,
		redo
	}
}

export type BuilderApi = ReturnType<typeof createBuilder>

export const BuilderKey: InjectionKey<BuilderApi> = Symbol("rb-builder")

export function useBuilderContext(): BuilderApi {
	const b = inject(BuilderKey)
	if (!b) throw new Error("useBuilderContext must be used within the Response Builder")
	return b
}
