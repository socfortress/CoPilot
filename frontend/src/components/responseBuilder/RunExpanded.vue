<template>
	<section ref="rootEl" class="rb-runx rb-scope" aria-label="Run steps" data-testid="rb-run-expanded">
		<div class="rb-runx-cols">
			<!-- left: what the run is, what it runs on, how far it is; Cancel and History -->
			<aside class="rbc-pane rb-runx-side rb-runx-side--l" aria-label="Run">
				<div class="rbc-hd">
					<span class="rbc-x rb-runx-title" :title="runId ? `Run ${runId}` : undefined">
						<template v-if="runId">
							Run #{{ shortId }}
							<span v-if="startedClock" class="rb-runx-title-time">· {{ startedClock }}</span>
						</template>
						<template v-else>New run</template>
					</span>
					<button
						ref="collapseEl"
						type="button"
						class="rbc-btn rbc-btn--ter rbc-btn--s"
						title="Back to the canvas (Esc)"
						data-test="runx-collapse"
						@click="runExpanded = false"
					>
						<Icon name="carbon:minimize" :size="13" />
						Collapse
					</button>
				</div>
				<div class="rbc-pb rb-runx-side-body">
					<div class="rbc-fld">
						<span class="rbc-lb">Runs on</span>
						<div class="rbc-card rb-runx-on" data-test="runx-on">
							<template v-if="onAlertId">
								<span class="rbc-b6 rb-runx-on-name">
									<AlertLink :alert-id="onAlertId">Alert #{{ onAlertId }}</AlertLink>
									<template v-if="onAlertName"> · {{ visibleText(onAlertName) }}</template>
								</span>
								<span v-if="onAlertMeta" class="rbc-mu rbc-t11 rb-runx-on-meta">{{ onAlertMeta }}</span>
							</template>
							<span v-else class="rbc-b6">No alert</span>
						</div>
					</div>
					<dl v-if="facts.length" class="rbc-fld rb-runx-facts">
						<div v-for="f in facts" :key="f.k" class="rbc-kv rb-runx-fact">
							<dt class="rbc-mu">{{ f.k }}</dt>
							<dd class="rbc-mono rbc-t12"><Breakable :text="f.v" mono /></dd>
						</div>
					</dl>
					<div class="rbc-sep" />
					<div class="rbc-fld">
						<div class="rb-runx-progress-head">
							<span class="rbc-lb">Progress</span>
							<span v-if="steps.length" class="rbc-mu rbc-t11" data-test="runx-count">{{ doneCount }} of {{ steps.length }} steps</span>
						</div>
						<!-- the bar is decoration: the legend under it says every group in words -->
						<div class="rb-runx-bar" aria-hidden="true">
							<i v-for="g in groups" :key="g.group" :class="`is-${g.group}`" :style="{ flexGrow: g.count }" />
						</div>
						<ul v-if="legend.length" class="rb-runx-legend" data-test="runx-legend">
							<li v-for="g in legend" :key="g.group">
								<i class="rbc-dot" :class="DOT_CLASS[g.group]" />
								{{ groupText(g.group, g.count) }}
							</li>
						</ul>
						<p v-else class="rb-runx-quiet">{{ steps.length ? "Nothing has run yet." : "No blocks on the canvas." }}</p>
					</div>
				</div>
				<div class="rbc-pf">
					<!-- only when the server says this analyst may cancel the open run -->
					<button
						v-if="canCancelRun"
						type="button"
						class="rbc-btn rbc-btn--err rbc-btn--wide"
						data-test="runx-cancel"
						:disabled="!!deciding"
						@click="cancelRun"
					>
						<Icon name="carbon:close-outline" :size="15" />
						Cancel run
					</button>
					<!-- the past runs (the Run pane's own History): picking one reopens it, launching nothing -->
					<RunHistory :count="false" />
				</div>
			</aside>

			<!-- middle: every block of the run as a card, in run order, then the End -->
			<div ref="mainEl" class="rb-runx-main" :role="steps.length ? 'list' : undefined" aria-label="Steps">
				<p v-if="!steps.length" class="rb-runx-none">
					Nothing has run yet. Launch or dry-run the playbook: each block appears here as it runs, with its result, and
					with its approval or question in line.
				</p>
				<article
					v-for="(s, i) in steps"
					:key="s.id"
					:ref="el => setCardEl(s.id, el)"
					role="listitem"
					class="rbc-card rb-runx-step"
					:class="{ 'is-open': isOpen(s.id), 'is-pending': s.group === 'idle', 'is-sel': s.id === selectedId }"
				>
					<!-- the step's row: its place in the run, name, what it did, state and time; it opens the step's result -->
					<button
						type="button"
						class="rb-runx-row"
						:aria-expanded="isOpen(s.id) ? 'true' : 'false'"
						:aria-controls="`${DETAIL_PREFIX}-${i}`"
						:data-test="`runx-row-${s.id}`"
						@click="toggle(s.id)"
					>
						<span class="rbc-stepn rb-runx-num">{{ s.n }}</span>
						<span class="rb-runx-text">
							<span class="rbc-b6 rb-runx-name"><Breakable :text="s.label" /></span>
							<span v-if="s.sub" class="rbc-t11 rb-runx-sub" :class="`tone-${s.subTone}`" :title="s.subTitle || undefined">{{ s.sub }}</span>
						</span>
						<span v-if="s.status" class="rbc-tag rb-runx-state" :class="TAG_CLASS[s.status.tone]">
							<Icon :name="s.status.icon" :size="12" />
							{{ s.status.word }}
						</span>
						<span v-else class="rbc-tag rb-runx-state rb-runx-notrun">{{ NOT_STARTED }}</span>
						<span class="rbc-time rb-runx-dur">{{ s.duration }}</span>
						<Icon :name="isOpen(s.id) ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" class="rb-runx-caret" />
					</button>
					<!-- what the step needs from a person, always in view (never behind the row's fold) -->
					<div v-if="s.decision" class="rb-runx-decisions">
						<BlockDecisions :node="s.node" />
					</div>
					<div v-if="isOpen(s.id)" :id="`${DETAIL_PREFIX}-${i}`" class="rb-runx-detail">
						<!-- a step that gathered rows opens on them (the viewer falls back to its Summary without any); a
						     failed one on its error. Drawn as in the right pane: no box, no second header, the table's tools behind
					     one button -->
						<ResultViewer
							v-if="s.node.data.result"
							pane
							:initial-tab="s.group === 'ok' ? 'table' : 'summary'"
							:result="s.node.data.result"
							:node-id="s.id"
							:label="s.label"
							:block-labels="nodeLabels"
							:node-type="s.node.data.def.type"
						/>
						<p v-else class="rb-runx-none">No result yet: this block has not run.</p>
					</div>
				</article>
				<!-- the End: how the run ended, and its summary posted to the alert -->
				<div v-if="steps.length" ref="endEl" role="listitem" class="rbc-card rb-runx-end" :class="{ 'is-pending': !runEnded }" data-test="runx-end">
					<span class="rbc-stepn">{{ steps.length + 1 }}</span>
					<span class="rb-runx-text">
						<span class="rbc-b6 rb-runx-endname">End</span>
						<span v-if="outcome" class="rbc-t11 rb-runx-sub" :class="`tone-${outcome.tone}`" data-test="runx-outcome">{{ outcome.text }}</span>
						<span v-if="endNotice" class="rbc-t11 rb-runx-sub" :class="`tone-${endNotice.view.tone}`" role="status">{{ endNotice.reason }}</span>
					</span>
					<!-- once posted: who posted the summary and when, as text that wraps -->
					<span v-if="summaryButton === 'posted'" class="rb-runx-posted" :title="summaryPostedHint || undefined" data-test="runx-summary-posted">
						<Icon name="carbon:checkmark-outline" :size="14" />
						<span>{{ summaryButtonLabel }}</span>
					</span>
					<button
						v-else-if="summaryButton === 'ready' || summaryWaits"
						type="button"
						class="rbc-btn rbc-btn--ter rbc-btn--s rb-runx-post"
						data-test="runx-post-summary"
						:disabled="summaryWaits || postingSummary"
						:aria-busy="postingSummary ? 'true' : undefined"
						:title="summaryTitle"
						@click="postSummary"
					>
						<Icon name="carbon:document-add" :size="13" />
						{{ postingSummary ? "Posting the summary" : "Post summary to the alert" }}
					</button>
				</div>
			</div>

			<!-- right: the playbook's graph, small, and the selected step's details -->
			<aside class="rbc-pane rb-runx-side rb-runx-side--r" aria-label="Flow map and step details">
				<div class="rbc-hd">
					<span class="rbc-x">Flow map</span>
					<span class="rb-runx-map-note">read-only · click to jump</span>
				</div>
				<RunFlowMap :steps :selected-id @jump="jumpTo" />
				<RunStepDetails :step="selectedStep" />
			</aside>
		</div>
	</section>
</template>

<script setup lang="ts">
// The run, expanded: a page of three columns over the editor's body. Left: the run (its id and time, what it runs
// on, its inputs, its progress), Cancel and History. Middle: every block of the run as a step, in run order; a
// step's row opens its result in line (ResultViewer, as the right pane shows it), a step waiting for a person shows
// its decision (BlockDecisions) without being opened, and the End closes the list with the run's outcome and Post
// summary. Right: the flow map (RunFlowMap: a click jumps to a step) and the selected step's details, inputs, JSON
// and log (RunStepDetails). Opening a step selects its block, so collapsing lands on the same block on the canvas.
// Focus moves to Collapse as the page opens and back to the Run pane's expand button as it closes; Esc closes it.
import type { ComponentPublicInstance } from "vue"
import type { Tone } from "./blockView"
import type { RunStep, StepGroup } from "./runSteps"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { useEventListener } from "@vueuse/core"
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { statusLabel } from "@/components/incidentManagement/common/status"
import { SUMMARY_FINAL_STATUSES } from "@/views/responseBuilder/summaryPost"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import AlertLink from "./AlertLink.vue"
import { approvalDeadlineMs, expiryView } from "./approvalCard"
import BlockDecisions from "./BlockDecisions.vue"
import { clockText, durationText, isoMs, nodeDurationPrecision, resultStatusView, RUN_STATUS_VIEW, runEndNotice } from "./blockView"
import Breakable from "./Breakable.vue"
import { DERIVED_PREFIX, END_ID, runOutcomeText } from "./graphView"
import { durationMsOf } from "./nodeIo"
import { promptDeadlineMs, promptExpiryText } from "./promptExpiry"
import ResultViewer from "./ResultViewer.vue"
import RunFlowMap from "./RunFlowMap.vue"
import RunHistory from "./RunHistory.vue"
import { viewedRunEntities } from "./runLog"
import RunStepDetails from "./RunStepDetails.vue"
import { groupCounts, groupText, NOT_STARTED, stepGroup, stepOrder } from "./runSteps"
import { isShuffleAction, isShuffleWorkflow } from "./shuffle"
import { isShuffleWaiting } from "./shuffleWaiting"
import { isRollup } from "./subplaybookRuns"
import { visibleText } from "./untrustedText"
import { ignoresEscape, layerOwnsEscape } from "./workspace"

const {
	ENTITY_TYPES,
	nodes,
	runOrderIds,
	flowEdges,
	editorCovered,
	nodeLabels,
	selectedId,
	runExpanded,
	runId,
	runStatus,
	runAlertId,
	running,
	runProgress,
	alertSummary,
	customerCode,
	entities,
	lastPollAt,
	canCancelRun,
	cancelRun,
	deciding,
	summaryState,
	summaryButton,
	summaryButtonLabel,
	summaryPostedHint,
	postingSummary,
	postSummary,
	runUnavailableNotice
} = useBuilderContext()

const DETAIL_PREFIX = `rb-runx-${useId()}`
const SETTLED = new Set(["ok", "empty", "error", "denied", "blocked", "skipped", "expired", "withdrawn", "cancelled", "dismissed"])
/** A status tone as its tag class (a muted state is the plain tag). */
const TAG_CLASS: Readonly<Record<Tone, string>> = {
	success: "rbc-tag--ok",
	warning: "rbc-tag--warn",
	error: "rbc-tag--err",
	info: "rbc-tag--info",
	primary: "rbc-tag--pri",
	muted: ""
}
const DOT_CLASS: Readonly<Record<StepGroup, string>> = {
	ok: "rbc-dot--ok",
	failed: "rbc-dot--err",
	waiting: "rbc-dot--warn",
	running: "rb-runx-dot--info",
	would: "rb-runx-dot--info",
	closed: "",
	idle: "rbc-dot--off"
}

// the clock: "expires in N min" and "today" move with it, not only with a poll
const now = ref(Date.now())
let nowTimer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
	nowTimer = setInterval(() => {
		now.value = Date.now()
	}, 10_000)
})
onBeforeUnmount(() => {
	if (nowTimer) clearInterval(nowTimer)
})

// ---- opening and closing: the panes behind are inert, so focus would fall to the page's top
const rootEl = ref<HTMLElement | null>(null)
const collapseEl = ref<HTMLButtonElement | null>(null)
/** Whether focus is in this page, or nowhere (its control went with it). */
function holdsFocus(): boolean {
	const a = document.activeElement
	return !a || a === document.body || !!rootEl.value?.contains(a)
}
onMounted(() => {
	// what opened the page is inert by now (its focus may not have been dropped yet)
	const a = document.activeElement
	if (!a || a === document.body || a.closest("[inert]")) collapseEl.value?.focus({ preventScroll: true })
})
onBeforeUnmount(() => {
	if (!holdsFocus()) return
	const editor = rootEl.value?.closest(".rb") ?? document
	void nextTick(() => editor.querySelector<HTMLElement>("[data-test='run-expand']")?.focus({ preventScroll: true }))
})
// Esc goes back to the canvas, unless something open here (a menu, a dialog, the run history), a field or the approvals
// panel beside the editor takes it. On the document: after this page's own controls, before the editor's Esc (window)
useEventListener(document, "keydown", (e: KeyboardEvent) => {
	if (e.key !== "Escape" || editorCovered.value || ignoresEscape(e) || layerOwnsEscape(document) || !holdsFocus()) return
	e.preventDefault()
	runExpanded.value = false
})

// ---- the run's header and what it runs on
// the run's short handle, as the Run pane names it (6 characters)
const shortId = computed(() => (runId.value ? runId.value.slice(0, 6) : "")) // rb-allow-slice: a short run id; the whole id is the title and the "Run id" row
// when the run was launched, as the Run pane's header says it: the time of day for a run of today, else its date too
const startedClock = computed(() => {
	const local = clockText(runStatus.value?.created_at)?.local // "YYYY-MM-DD HH:MM:SS"
	if (!local) return ""
	const day = local.slice(0, 10) // rb-allow-slice: the date of a time
	const hm = local.slice(11, 16)
	const today = clockText(new Date(now.value).toISOString())?.local.slice(0, 10) // rb-allow-slice: the date of a time
	return day === today ? hm : `${day} ${hm}`
})
// the run's own alert once it has one, else the alert loaded in the builder (what a launch would run on)
const onAlertId = computed(() => (runId.value ? (runAlertId.value ?? runStatus.value?.alert_id ?? null) : (alertSummary.value?.alert_id ?? null)))
const onAlert = computed(() => (alertSummary.value && alertSummary.value.alert_id === onAlertId.value ? alertSummary.value : null))
const onAlertName = computed(() => onAlert.value?.alert_name ?? "")
const onAlertMeta = computed(() => {
	const a = onAlert.value
	// the alert's source and its status, as the Run pane and every alert list word it
	return a ? [a.source, a.status ? statusLabel(a.status) : ""].filter(Boolean).map(v => visibleText(v)).join(" · ") : ""
})
// the run's own entity values (its status's), never Run inputs edited since; the builder's before a run
const facts = computed(() => {
	const out: { k: string; v: string }[] = []
	const values = viewedRunEntities(runStatus.value, entities)
	for (const e of ENTITY_TYPES) {
		const v = values[e.key]
		if (v) out.push({ k: e.label, v })
	}
	const customer = runStatus.value?.customer_code || customerCode.value || alertSummary.value?.customer_code
	if (customer) out.push({ k: "Customer", v: customer })
	if (runStatus.value?.created_by) out.push({ k: "Launched by", v: runStatus.value.created_by })
	if (runId.value) out.push({ k: "Run id", v: runId.value })
	return out
})

// ---- the steps
function needsDecision(n: FlowNode): boolean {
	const r = n.data.result
	if (!r) return false
	if (n.data.def.type === "subplaybook") return true
	if (isRollup(r)) return false
	if (r.status === "awaiting_approval" || r.status === "running" || r.status === "awaiting_prompt" || r.status === "interrupted") return true
	return r.status === "error" && (isShuffleAction(n.data.def.type) || isShuffleWorkflow(n.data.def.type))
}

function capital(text: string): string {
	return text ? text.charAt(0).toUpperCase() + text.substring(1) : ""
}
/** The exact time a decision expires (or expired), for the line's tooltip. */
function expiryTitle(deadlineMs: number): string {
	const at = clockText(new Date(deadlineMs).toISOString())
	return at ? `${deadlineMs <= now.value ? "Expired" : "Expires"} at ${at.local} · UTC ${at.utc}` : ""
}
/** The line under a step's name: when its approval or prompt expires, its error, else its result's summary. */
function subLine(r: FlowNode["data"]["result"]): { text: string; tone: RunStep["subTone"]; title?: string } {
	if (!r) return { text: "", tone: "muted" }
	const received = typeof r.received_at === "number" ? r.received_at : lastPollAt.value
	if (r.status === "awaiting_approval") {
		const deadline = approvalDeadlineMs(r, received, runStatus.value?.created_at)
		if (deadline !== null) return { text: capital(expiryView(deadline, now.value).text), tone: "warning", title: expiryTitle(deadline) }
	}
	if (r.status === "awaiting_prompt") {
		const deadline = promptDeadlineMs(r.prompt_expires_in_seconds, r.prompt_expires_at, received)
		const text = promptExpiryText(deadline, now.value)
		if (text) return { text: capital(text), tone: "warning", title: expiryTitle(deadline) }
	}
	if (r.status === "error") return { text: visibleText(r.error || r.summary || ""), tone: "error" }
	if (isShuffleWaiting(r.status, r.data)) return { text: visibleText(r.error || r.summary || ""), tone: "warning" }
	return { text: visibleText(r.summary || ""), tone: "muted" }
}

const steps = computed<RunStep[]>(() => {
	const byId = new Map(nodes.value.map(n => [n.id, n]))
	// a data link between two cards is no path of the run
	const flow = flowEdges.value.filter(e => !String(e.id).startsWith(DERIVED_PREFIX))
	const timeOf = (id: string) => {
		const r = byId.get(id)?.data.result
		const started = isoMs(r?.started_at)
		return Number.isFinite(started) ? started : isoMs(r?.finished_at)
	}
	return stepOrder(runOrderIds.value, flow, timeOf)
		.map(id => byId.get(id))
		.filter((n): n is FlowNode => !!n)
		.map((n, i) => {
			const r = n.data.result ?? null
			const measured = durationMsOf(r)
			const span = r ? isoMs(r.finished_at) - isoMs(r.started_at) : Number.NaN
			// from its start to its end, as the Run pane's timeline says it for the same block
			const ms = Number.isFinite(span) ? span : measured
			const sub = subLine(r)
			return {
				id: n.id,
				node: n,
				n: i + 1,
				label: nodeLabels.value[n.id] || n.data.def.label,
				status: r ? resultStatusView(r) : null,
				group: stepGroup(r),
				sub: sub.text,
				subTone: sub.tone,
				subTitle: sub.title ?? "",
				duration: durationText(ms, nodeDurationPrecision(r) ?? "ms"),
				settled: !!r && SETTLED.has(r.status),
				decision: needsDecision(n)
			}
		})
})
const doneCount = computed(() => steps.value.filter(s => s.settled).length)
const groups = computed(() => groupCounts(steps.value))
// the legend names what happened; the steps not started are the rest of "N of M steps"
const legend = computed(() => groups.value.filter(g => g.group !== "idle"))
const selectedStep = computed(() => steps.value.find(s => s.id === selectedId.value) ?? null)

// The open steps: the selected block's starts open; a row's click opens or closes its step and selects its block. A
// step waiting for an answer or an approval opens by its row alone: its strip already says all its result holds so far.
function opensItself(id: string): boolean {
	const status = steps.value.find(s => s.id === id)?.node.data.result?.status
	return status !== "awaiting_prompt" && status !== "awaiting_approval"
}
const open = ref<Set<string>>(new Set(selectedId.value && opensItself(selectedId.value) ? [selectedId.value] : []))
function isOpen(id: string): boolean {
	return open.value.has(id)
}
function toggle(id: string) {
	const next = new Set(open.value)
	if (next.has(id)) {
		next.delete(id)
	} else {
		next.add(id)
		selectedId.value = id
	}
	open.value = next
}
// a block selected elsewhere (the flow map, the Run pane's timeline) opens its step here
watch(selectedId, id => {
	if (id && !open.value.has(id) && opensItself(id)) open.value = new Set([...open.value, id])
})

// The flow map's jump: select the step (which opens it) and bring its card into view.
const mainEl = ref<HTMLElement | null>(null)
const endEl = ref<HTMLElement | null>(null)
const cardEls = new Map<string, HTMLElement>()
function setCardEl(id: string, el: Element | ComponentPublicInstance | null) {
	if (el instanceof HTMLElement) cardEls.set(id, el)
	else cardEls.delete(id)
}
async function jumpTo(id: string) {
	if (id !== END_ID) {
		selectedId.value = id
		if (!open.value.has(id) && opensItself(id)) open.value = new Set([...open.value, id])
	}
	await nextTick()
	const el = id === END_ID ? endEl.value : cardEls.get(id)
	const main = mainEl.value
	if (!el || !main) return
	// the list scrolls on its own: the card's head lands at its top; in one column (a narrow view) the whole view scrolls
	if (main.scrollHeight > main.clientHeight) main.scrollTop = Math.max(0, el.offsetTop - main.offsetTop - 12)
	else el.scrollIntoView?.({ block: "nearest" })
}

// ---- the End: how the run ended, and its summary
const runEnded = computed(() => !!runStatus.value && !running.value && SUMMARY_FINAL_STATUSES.includes(runStatus.value.status))
const outcome = computed(() => {
	if (running.value && runProgress.value) {
		const v = RUN_STATUS_VIEW.running
		return { tone: v.tone, text: `${v.word} · ${runProgress.value.done} of ${runProgress.value.total} done` }
	}
	const s = runStatus.value
	return s ? runOutcomeText(s.status, s.dry_run === true, s.ok_count, s.node_count, s.nodes) : null
})
// why the run ended, when the status word can't say it (an internal error; a changed endpoint mode)
const endNotice = computed(() => runEndNotice(runStatus.value))
// a real run on an alert that has not ended yet: its summary can be posted once it has (said, never hidden)
const summaryWaits = computed(() => {
	const s = summaryState.value
	if (summaryButton.value !== "hidden" || runUnavailableNotice?.value) return false
	if (!s.runId || s.dryRun || s.runAlertId == null || s.posted) return false
	return s.builderAlertId == null || s.builderAlertId === s.runAlertId
})
const summaryTitle = computed(() => {
	if (summaryWaits.value) return "Available when the run has ended"
	return runAlertId.value ? `Posts a customer-visible comment on alert #${runAlertId.value}` : undefined
})
</script>

<style scoped lang="scss">
/* three columns filling the box the editor gives: the sides scroll on their own, the list between them too */
.rb-runx {
	container-type: inline-size; container-name: rb-runx;
	min-width: 0; min-height: 0; height: 100%; background: var(--rb-body); color: var(--rb-fg); font-size: 13px; line-height: 1.35;
	scrollbar-color: var(--rb-line) transparent;
}
.rb-runx-cols {
	display: grid; grid-template-columns: 248px minmax(0, 1fr) 300px; grid-template-rows: minmax(0, 1fr);
	min-width: 0; min-height: 0; height: 100%;
}
.rb-runx-side { min-width: 0; min-height: 0; }
.rb-runx-side--l { border-right: 1px solid var(--rb-hair); }
.rb-runx-side--r { border-left: 1px solid var(--rb-hair); overflow-y: auto; scrollbar-width: thin; }
.rb-runx-side-body { flex: 1 1 0; gap: 12px; overflow-y: auto; scrollbar-width: thin; }

.rb-runx-title { overflow-wrap: anywhere; }
.rb-runx-title-time {
	font-weight: 500; color: var(--rb-fg-3);
	white-space: nowrap; /* rb-nowrap: a date and time (16 characters), which would break at its hyphens */
}
.rb-runx-on {
	display: flex; flex-direction: column; gap: 2px; padding: 8px 10px; min-width: 0;
	.rb-runx-on-name, .rb-runx-on-meta { overflow-wrap: anywhere; }
}
.rb-runx-facts { margin: 0; gap: 0; }
.rb-runx-fact {
	align-items: flex-start; min-height: 22px; padding: 2px 0;
	dt { flex: none; font-weight: 400; }
	dd { margin: 0; min-width: 0; text-align: right; overflow-wrap: anywhere; }
}
.rb-runx-progress-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.rb-runx-bar {
	display: flex; gap: 2px; height: 6px; border-radius: 3px; background: var(--rb-fill);
	overflow: hidden; /* rb-clip: rounds the bar's ends; it holds no text */
	i { flex: 1 1 0; min-width: 2px; }
	.is-ok { background: var(--success-color); }
	.is-failed { background: var(--error-color); }
	.is-waiting { background: var(--warning-color); }
	.is-running, .is-would { background: var(--info-color); }
	.is-closed { background: var(--rb-fg-3); }
}
.rb-runx-legend {
	display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 0; padding: 0; list-style: none; font-size: 11px; color: var(--rb-fg-2);
	li { display: flex; align-items: center; gap: 4px; }
}
.rb-runx-dot--info { background: var(--info-color); }
.rb-runx-quiet { margin: 0; font-size: 11px; line-height: 1.4; color: var(--rb-fg-2); }

/* the list of steps */
.rb-runx-main {
	display: flex; flex-direction: column; gap: 8px; min-width: 0; min-height: 0; padding: 12px; overflow-y: auto;
	background: var(--rb-body); scrollbar-width: thin;
}
.rb-runx-none { margin: 0; font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); }
.rb-runx-step {
	flex: none; min-width: 0;
	&.is-pending { opacity: 0.6; }
	&.is-sel { border-color: color-mix(in srgb, var(--primary-color) 60%, var(--rb-hair)); }
}
.rb-runx-row, .rb-runx-end { display: flex; align-items: center; gap: 10px; min-width: 0; padding: 9px 12px; }
.rb-runx-row {
	width: 100%; border: 0; border-radius: var(--rb-r); background: none; color: inherit; font: inherit; text-align: left; cursor: pointer;
	&:hover { background: color-mix(in srgb, var(--rb-fg) 3%, transparent); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
}
.rb-runx-text { flex: 1 1 0; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.rb-runx-name, .rb-runx-endname { overflow-wrap: anywhere; }
.rb-runx-sub {
	line-height: 1.35; overflow-wrap: anywhere; color: var(--rb-fg-2);
	&.tone-error { color: var(--rb-ink-error); }
	&.tone-warning { color: var(--rb-ink-warning); }
	&.tone-success { color: var(--rb-ink-success); }
	&.tone-info { color: var(--rb-ink-info); }
}
.rb-runx-state { max-width: 45%; overflow-wrap: anywhere; }
.rb-runx-dur { flex: none; min-width: 40px; text-align: right; }
.rb-runx-caret { flex: none; color: var(--rb-fg-3); }
/* a step waiting for someone: its decision as a strip in the card */
.rb-runx-decisions {
	border-top: 1px solid color-mix(in srgb, var(--warning-color) 30%, transparent);
	background: color-mix(in srgb, var(--warning-color) 7%, transparent);
	:deep(.rb-decisions) { padding: 10px 12px; }
}
.rb-runx-step > .rb-runx-decisions:last-child { border-radius: 0 0 var(--rb-r) var(--rb-r); }
/* the step's result fills the card, right under its row, which already says the block's name, state and time */
.rb-runx-detail {
	min-width: 0; border-top: 1px solid var(--rb-hair);
	> .rb-runx-none { padding: 10px 12px; }
}
.rb-runx-end {
	flex: none; flex-wrap: wrap;
	&.is-pending .rbc-stepn, &.is-pending .rb-runx-endname { opacity: 0.6; }
}
.rb-runx-posted {
	display: flex; align-items: flex-start; gap: 6px; min-width: 0; max-width: 60%; overflow-wrap: anywhere;
	font-size: 12px; font-weight: 600; line-height: 1.4; color: var(--rb-ink-success);
	:deep(svg) { flex: none; margin-top: 2px; }
}
.rb-runx-map-note { font: 500 11px/1.3 var(--font-family); color: var(--rb-fg-3); text-align: right; }

/* narrower than three columns hold: the map and the details go under the list, side by side (each still scrolls on
   its own) */
@container rb-runx (min-width: 601px) and (max-width: 900px) {
	.rb-runx-cols { grid-template-columns: 248px minmax(0, 1fr); grid-template-rows: minmax(0, 3fr) minmax(0, 2fr); }
	.rb-runx-side--l { grid-row: 1 / span 2; }
	.rb-runx-side--r {
		grid-column: 2; display: grid; grid-template-columns: 260px minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr);
		border-left: 0; border-top: 1px solid var(--rb-hair); overflow: visible;
		> .rbc-hd { grid-column: 1 / -1; }
		:deep(.rb-fmap) { max-height: none; /* rb-cap: lifts the map's cap: beside the details it has the row's height */ border-bottom: 0; border-right: 1px solid var(--rb-hair); }
		:deep(.rb-sdet) { min-height: 0; }
	}
}
/* a phone's width: one column, the whole view scrolls */
@container rb-runx (max-width: 600px) {
	.rb-runx-cols { display: flex; flex-direction: column; overflow-y: auto; }
	.rb-runx-side, .rb-runx-main { flex: none; overflow: visible; }
	.rb-runx-side--l { border-right: 0; border-bottom: 1px solid var(--rb-hair); }
	.rb-runx-side--r { border-left: 0; border-top: 1px solid var(--rb-hair); }
	.rb-runx-side-body { flex: none; overflow: visible; }
}
</style>
