<template>
	<div
		ref="rootEl"
		class="pb-node"
		:class="[
			`cat-${category}`,
			data.result ? `st-${data.result.status}` : '',
			dryClass,
			issue ? (issue.severity === 'warning' ? 'iss-warning' : 'iss-error') : '',
			{ selected, pulsing: pulse, overview, 'ov-grown': ovGrown, 'dir-lr': direction === 'LR' },
		]"
		:style="cardStyle"
	>
		<Handle type="target" :position="targetPos" class="pb-handle" />

		<div class="pb-head">
			<span class="pb-tile"><Icon :name="rbIcon(data.def.icon)" :size="16" /></span>
			<span class="pb-head-text">
				<span ref="titleEl" class="pb-title"><Breakable :text="data.name || data.def.label" mono /></span>
				<span class="pb-subtitle"><Breakable :text="sub.app" /> · <Breakable :text="sub.action" /></span>
			</span>
			<span v-if="data.notes" class="pb-note" role="note" :title="visibleText(data.notes)">
				<Icon name="carbon:notebook" :size="12" />
			</span>
			<span
				v-if="issue"
				class="pb-issue"
				:class="issue.severity === 'warning' ? 'tone-warning' : 'tone-error'"
				role="note"
				:title="issueTitle"
				:aria-label="issueTitle"
			>
				<Icon :name="issue.severity === 'warning' ? 'carbon:warning-alt' : 'carbon:warning-alt-filled'" :size="12" />
				<span>{{ issue.items.length }} issue{{ issue.items.length === 1 ? "" : "s" }}</span>
			</span>
			<span v-if="status" class="pb-status" :class="[`tone-${status.tone}`, { 'pb-status--long': status.hint }]" :title="status.hint || undefined">
				<Icon :name="status.icon" :size="12" :class="{ 'pb-spin': data.result?.status === 'running' }" />
				<span>{{ status.word }}</span>
			</span>
		</div>
		<div v-if="attempt" class="pb-attempt">
			<Icon name="carbon:repeat" :size="12" />
			<span>{{ attempt }}</span>
		</div>
		<!-- SBD-11: what the status word can't say (fixed CoPilot text), e.g. a dry run that didn't check a Shuffle block -->
		<div v-if="!overview && status?.hint" class="pb-status-hint" data-test="pb-status-hint">{{ status.hint }}</div>

		<div v-if="identifier" class="pb-ident">
			<span v-if="identifier.kind === 'empty'" class="pb-ident-unset">
				<Icon name="carbon:warning-alt" :size="12" />
				<span>{{ identifier.prompt }}</span>
			</span>
			<span v-else-if="identifier.kind === 'unstored'" class="pb-ident-note">{{ identifier.text }}</span>
			<template v-else>
				<span v-if="playbookName" class="pb-ident-name"><Breakable :text="playbookName" /></span>
				<Breakable :text="identifier.text" mono />
			</template>
		</div>

		<!-- DE-7: a logic block reads as a sentence (If value is greater than compare); its operands are untrusted text, whole -->
		<div v-if="!overview && sentence" class="pb-sentence" data-test="pb-sentence">
			<BlockSentence :sentence size="card" />
		</div>

		<div v-if="hiddenChars" class="pb-hidden-warn" role="note">
			<Icon name="carbon:warning-alt-filled" :size="12" />
			<span>{{ HIDDEN_CHARS_WARNING }}</span>
		</div>

		<!-- SH4: Shuffle is refusing this customer's runs (the block can still be placed and configured) -->
		<div v-if="!overview && runsBlocked" class="pb-hidden-warn" role="note" data-test="pb-runs-blocked">
			<Icon name="carbon:warning-alt-filled" :size="12" />
			<span>{{ visibleText(runsBlocked) }}</span>
		</div>

		<!-- RB-12D: this block's configuration isn't in place on this deployment (the server's fixed reason, as text): a warning, the run still decides -->
		<div v-if="!overview && mayNotRun" class="pb-hidden-warn pb-may-not-run" role="note" data-test="pb-may-not-run">
			<Icon name="carbon:warning-alt" :size="12" />
			<span class="pb-mnr-text">
				<strong>{{ MAY_NOT_RUN_WORD }}</strong>
				<span v-for="(r, i) in mayNotRun" :key="i" class="pb-mnr-reason">{{ visibleText(r) }}</span>
			</span>
		</div>
		<div
			v-if="overview && mayNotRun"
			class="pb-hidden-warn pb-may-not-run"
			role="note"
			data-test="pb-may-not-run"
			:title="mayNotRunTitle"
			:aria-label="mayNotRunTitle"
		>
			<Icon name="carbon:warning-alt" :size="12" />
			<span>{{ MAY_NOT_RUN_WORD }}</span>
		</div>

		<div v-if="overview && inputs.rows.length" class="pb-inputs pb-in-optional pb-ov-inputs">
			+{{ inputs.rows.length }} input{{ inputs.rows.length === 1 ? "" : "s" }}
		</div>
		<div v-if="!overview && showInputs && (inputs.rows.length || inputs.optionalUnset || launched)" class="pb-inputs">
			<div v-if="launched" class="pb-launched">
				<Icon name="carbon:locked" :size="12" />
				<span>{{ launchedNote }}</span>
			</div>
			<div v-for="row in inputs.rows" :key="row.name" class="pb-in">
				<template v-if="row.param">
					<div class="pb-in-val pb-param">
						<Breakable :text="row.label" mono />
						<span class="pb-param-eq"> = </span>
						<span class="pb-lit" :class="{ 'pb-collapsed': isCollapsed(row.name, row.text) }">{{ visibleText(row.text) }}</span>
					</div>
				</template>
				<template v-else>
					<span class="pb-in-label">{{ row.label }}</span>
					<div v-if="BAD_KINDS.has(row.kind)" class="pb-in-val pb-in-bad">
						<Icon name="carbon:warning-alt" :size="12" />
						<Breakable :text="row.text" mono />
					</div>
					<div v-else-if="row.kind === 'literal'" class="pb-in-val">
						<span class="pb-lit" :class="{ 'pb-collapsed': isCollapsed(row.name, row.text) }">{{ visibleText(row.text) }}</span>
					</div>
					<div v-else class="pb-in-val">
						<Breakable :text="row.text" mono />
						<span v-if="row.value" class="pb-in-cur"> = <Breakable :text="row.value" mono /></span>
					</div>
				</template>
				<!-- CF-8: an optional binding and what it reads when its block didn't run, whole (a long one behind Show all) -->
				<div v-if="row.optional" class="pb-in-opt" data-test="pb-in-optional">
					<span class="pb-in-opt-label">if not run:</span>
					<span class="pb-lit" :class="{ 'pb-collapsed': isCollapsed(`${row.name}:default`, row.fallback ?? '') }">{{
						row.fallback ? visibleText(row.fallback) : "(empty text)"
					}}</span>
					<button
						v-if="needsCollapse(row.fallback ?? '')"
						type="button"
						class="pb-more nodrag nopan nokey"
						data-test="pb-in-optional-more"
						:aria-expanded="open[`${row.name}:default`] ? 'true' : 'false'"
						@dblclick.stop
						@click.stop="toggle(`${row.name}:default`)"
					>
						{{ open[`${row.name}:default`] ? "Show less" : collapseLabel(row.fallback ?? "") }}
					</button>
				</div>
				<button
					v-if="(row.kind === 'literal' || row.param) && needsCollapse(row.text)"
					type="button"
					class="pb-more nodrag nopan nokey"
					:aria-expanded="open[row.name] ? 'true' : 'false'"
					@dblclick.stop
					@click.stop="toggle(row.name)"
				>
					{{ open[row.name] ? "Show less" : collapseLabel(row.text) }}
				</button>
				<div v-if="row.warning" class="pb-in-warn">
					<Icon name="carbon:warning-alt" :size="12" />
					<span>{{ row.warning }}</span>
				</div>
			</div>
			<div v-if="inputs.optionalUnset" class="pb-in-optional">
				{{ inputs.optionalUnset }} optional input{{ inputs.optionalUnset === 1 ? "" : "s" }} not set
			</div>
		</div>
		<div v-else-if="!overview && !showInputs" class="pb-inputs pb-in-optional">Inputs are not stored with a reopened run</div>

		<div v-if="!overview && cardBadges.length" class="pb-badges">
			<span v-for="b in cardBadges" :key="b.key" class="pb-badge" :class="`tone-${b.tone}`" :data-test="`pb-badge-${b.key}`">
				<Icon :name="b.icon" :size="12" />
				<Breakable :text="b.word" />
			</span>
		</div>

		<div v-if="!overview && resultText" class="pb-result" :class="{ 'pb-result-err': resultIsError }">
			<span class="pb-lit" :class="{ 'pb-collapsed': isCollapsed('__result__', resultText) }">{{ visibleText(resultText) }}</span>
			<button
				v-if="needsCollapse(resultText)"
				type="button"
				class="pb-more nodrag nopan nokey"
				:aria-expanded="open.__result__ ? 'true' : 'false'"
				@dblclick.stop
				@click.stop="toggle('__result__')"
			>
				{{ open.__result__ ? "Show less" : "Show more" }}
			</button>
		</div>

		<!-- RB-29D: the stored result was cut to its size limit (nothing is cut further here; the Data pane says what) -->
		<div v-if="!overview && resultCut" class="pb-result-cut" role="note" data-test="pb-result-cut">
			<Icon name="carbon:warning-alt" :size="12" />
			<span class="pb-result-cut-t">{{ visibleText(resultCut) }}</span>
		</div>

		<!-- RB-7D: a (non-Shuffle) loop that stopped early: why, with the server's fixed reason (untrusted text, whole) -->
		<div v-if="!overview && loopStop" class="pb-loop-stop" role="note" data-test="pb-loop-stop">
			<StatusChip :view="loopStop.view" />
			<span class="pb-loop-stop-t">{{ visibleText(loopStop.text) }}</span>
		</div>

		<!--
			DE-5: the card's one action once the run reached it (design section 3.4 item 5): "Review approval" or "Answer"
			open the block's Configure tab, where its decision card sits; anything else "View results" in the Data pane.
			Never an Approve or Deny here. Hidden in the overview, like every other detail row.
		-->
		<div v-if="!overview && action" class="pb-foot" data-test="pb-foot">
			<button
				type="button"
				class="pb-act nodrag nopan nokey"
				:class="{ 'pb-act-warning': action.tone === 'warning' }"
				:data-test="`pb-act-${action.kind}`"
				:aria-label="actionAriaLabel"
				@click.stop="onAction"
				@dblclick.stop
			>
				<Icon v-if="action.kind !== 'results'" :name="action.icon" :size="12" />
				<span>{{ action.label }}</span>
				<Icon v-if="action.kind === 'results'" :name="action.icon" :size="12" />
			</button>
		</div>

		<!--
			A Decision has three source handles: a default (centre) for a plain / "always" edge, plus the named
			true and false handles. The default is rendered FIRST so a branch-less edge (sourceHandle undefined)
			attaches here — Vue Flow resolves a null handle id to the first source handle — instead of borrowing
			the True handle and reading as the True branch. Every other block has one handle.
			CF-7: a block that can fail also has a square "failure" handle on its side (right for top-to-bottom, bottom
			for left-to-right), AFTER the default one so a null handle id still resolves to the default.
		-->
		<template v-if="isDecision">
			<Handle type="source" :position="sourcePos" class="pb-handle pb-handle-default" :style="branchStyle('50%')" />
			<Handle id="true" type="source" :position="sourcePos" class="pb-handle pb-handle-true" :style="branchStyle('28%')" />
			<Handle id="false" type="source" :position="sourcePos" class="pb-handle pb-handle-false" :style="branchStyle('72%')" />
		</template>
		<Handle v-else type="source" :position="sourcePos" class="pb-handle" />
		<Handle
			v-if="canFail"
			id="failure"
			type="source"
			:position="failurePos"
			class="pb-handle pb-handle-failure"
			title="Run on failure: drag to the block that handles this block's error"
			aria-label="Run on failure"
		/>

		<!-- Add the next block, connected to this one one rank down (shown on hover, selection or keyboard focus). -->
		<button type="button" class="pb-add nodrag nopan nokey" title="Add the next block" @click.stop="emitAdd" @dblclick.stop>
			<Icon name="carbon:add" :size="14" />
		</button>
	</div>
</template>

<script setup lang="ts">
import type { Badge, BindingKind } from "./blockView"
import type { LayoutDirection } from "./graphView"
import type { NodeIssueMark, PlaybookBinding, PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { Handle, Position } from "@vue-flow/core"
import { computed, inject, onMounted, onUpdated, ref } from "vue"
import Icon from "@/components/common/Icon.vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { blockSubtitle } from "./blockNames"
import { labelSelectRows, sentenceForNode } from "./blockSentence"
import BlockSentence from "./BlockSentence.vue"
import {
	attemptText,
	blockBadges,
	cardAction,
	cardIdentifier,
	categoryOf,
	collapseLabel,
	dryRunResultRefused,
	inputRows,
	isDryRunResult,
	launchedInputs,
	needsCollapse,
	own,
	resultStatusView
} from "./blockView"
import Breakable from "./Breakable.vue"
import { decisionReasonOf, REASON_LABEL } from "./decisionReason"
import { rbIcon } from "./icons"
import { lookupBudgetBadge, loopStopView } from "./loopStop"
import { blockMayNotRun, MAY_NOT_RUN_WORD } from "./mayNotRun"
import { fitOverviewScale, OVERVIEW_ZOOM, overviewNameScale } from "./overlap"
import { resultCutLine } from "./resultShape"
import { isShuffleType } from "./shuffle"
import StatusChip from "./StatusChip.vue"
import { hasHiddenChars, HIDDEN_CHARS_WARNING, visibleText } from "./untrustedText"

interface NodeData {
	def: PlaybookNodeType & { taint?: string }
	bindings: Record<string, PlaybookBinding>
	result: PlaybookNodeRun | null
	foreach?: { node: string; path?: string | null } | null
	/** D09: the analyst's name for the block, whether it was renamed by hand, and their notes. */
	name?: string | null
	nameCustom?: boolean
	notes?: string | null
}

// Vue Flow hands every node slot its position, dimensions and event handlers; none of them belong
// on the card's DOM (they would render as "[object Object]" attributes).
defineOptions({ inheritAttrs: false })

const props = withDefaults(
	defineProps<{
		id: string
		data: NodeData
		selected?: boolean
		nodeLabels?: Record<string, string>
		entities?: Record<string, string>
		/** Saved playbook and template names by id, for a sub-playbook block. */
		playbookNames?: Record<string, string>
		/** D12: the canvas flow direction (handles face down/up for TB, right/left for LR). */
		direction?: LayoutDirection
		/** The canvas zoom; below 0.6 the card collapses to an overview. */
		zoom?: number
		/** Briefly highlighted by "Go to block". */
		pulse?: boolean
		/** D22: the server's live validation issues on this block (a red / amber ring and a badge). */
		issue?: NodeIssueMark | null
		/** SH4: the Shuffle app's runs-blocked warning, shown on Shuffle blocks only; null when runs are accepted. */
		shuffleRunsBlocked?: string | null
	}>(),
	{ direction: "TB", zoom: 1, pulse: false, issue: null, shuffleRunsBlocked: null }
)

// D11: the "+" asks the view to open the block menu one rank below this block, connected to it.
// DE-5: the footer button asks the view to open this block's Configure tab or its results.
const emit = defineEmits<{
	(e: "add-after", payload: { id: string; x: number; y: number }): void
	(e: "open-config", id: string): void
	(e: "view-results", id: string): void
}>()

/** Input rows drawn as a problem: unset, a missing block, an unknown run input. */
const BAD_KINDS: ReadonlySet<BindingKind> = new Set(["empty", "node-missing", "entity-unknown"])

const open = ref<Record<string, boolean>>({})

const labels = computed(() => props.nodeLabels ?? {})
const runEntities = computed(() => props.entities ?? {})
const category = computed(() => categoryOf(props.data.def))
const isDecision = computed(() => props.data.def.type === "decision")
// CF-7: a block that can end in an error offers a "Run on failure" handle, on the side the flow does not use.
const canFail = computed(() => props.data.def.can_fail === true)
const failurePos = computed(() => (props.direction === "LR" ? Position.Bottom : Position.Right))
// D12: the handle positions follow the flow direction, so Vue Flow re-routes every edge when it changes.
const sourcePos = computed(() => (props.direction === "LR" ? Position.Right : Position.Bottom))
const targetPos = computed(() => (props.direction === "LR" ? Position.Left : Position.Top))
// A Decision's three branch handles offset along the handle edge: left:% along the bottom (TB), top:% along
// the right side (LR). The handle ids stay "true"/"false"/default so branch routing is unchanged.
function branchStyle(pct: string): Record<string, string> {
	return props.direction === "LR" ? { top: pct } : { left: pct }
}
// Below 0.6 zoom the card shows only its head and a "+N inputs" line; its name grows so it stays readable (never
// clamped — the full value is kept). DE-8: the growth is a layout-affecting font size (overlap.overviewNameScale: at
// most 2.2, and within 3 lines of the title column), so the name wraps inside its card instead of painting over the
// next one. --rb-ov is 1 at normal zoom (no-op).
const overview = computed(() => (props.zoom ?? 1) < OVERVIEW_ZOOM)
const runsBlocked = computed(() => (isShuffleType(props.data.def.type) && props.shuffleRunsBlocked ? props.shuffleRunsBlocked : ""))
// RB-12D: the block's type isn't available on this deployment, or a `block_unavailable` warning names it
const mayNotRun = computed(() => blockMayNotRun(props.data.def, props.issue))
const mayNotRunTitle = computed(() => [MAY_NOT_RUN_WORD, ...(mayNotRun.value ?? []).map(r => visibleText(r))].join("\n"))
// DE-8: the overview card is never taller or wider than the full-size card, the box the layout and the overlap
// resolver space cards by. The card keeps its last full-size box (measured whenever it lays out at full size, the
// builder's settle measurement in overview included); in the overview it takes that width (so the grown name has the
// full column) and the name's scale is fitted down until the card's height fits under it (overlap.fitOverviewScale).
// The fit runs in onUpdated, before the browser's next paint and resize observation, so no overflowing size is
// ever painted or reported to the layout.
const rootEl = ref<HTMLElement | null>(null)
const titleEl = ref<HTMLElement | null>(null)
const fullBox = ref<{ w: number; h: number } | null>(null)
const fitted = ref<{ base: number; full: number; scale: number } | null>(null)
const ovBase = computed(() => overviewNameScale(props.zoom, visibleText(props.data.name || props.data.def.label).length))
const ovEffective = computed(() => {
	const f = fitted.value
	return f && f.base === ovBase.value && f.full === (fullBox.value?.h ?? 0) ? Math.min(f.scale, ovBase.value) : ovBase.value
})
const ovScale = computed(() => String(ovEffective.value))
const ovGrown = computed(() => overview.value && ovEffective.value > 1)
const cardStyle = computed(() => {
	const style: Record<string, string> = { "--rb-ov": ovScale.value }
	if (overview.value && fullBox.value) style["--rb-full-w"] = `${fullBox.value.w}px`
	return style
})
function measureCard() {
	const el = rootEl.value
	if (!el) return
	const w = el.offsetWidth
	const h = el.offsetHeight
	if (!overview.value) {
		if (w > 0 && h > 0 && (fullBox.value?.w !== w || fullBox.value?.h !== h)) fullBox.value = { w, h }
		return
	}
	const scale = ovEffective.value
	if (scale <= 1) return
	const next = fitOverviewScale(scale, h, fullBox.value?.h ?? 0, titleEl.value?.offsetHeight ?? 0)
	if (next !== scale) fitted.value = { base: ovBase.value, full: fullBox.value?.h ?? 0, scale: next }
}
onMounted(measureCard)
onUpdated(measureCard)
function emitAdd(evt: MouseEvent) {
	const host = (evt.currentTarget as HTMLElement).closest(".pb-node") as HTMLElement | null
	const r = host?.getBoundingClientRect()
	// The next block (and its menu) opens where the "+" sits: below the card for top-to-bottom, to its right
	// for left-to-right — matching the source handle this card's `direction` now faces.
	if (props.direction === "LR") {
		emit("add-after", { id: props.id, x: r ? r.right : evt.clientX, y: r ? r.top + r.height / 2 : evt.clientY })
		return
	}
	emit("add-after", { id: props.id, x: r ? r.left + r.width / 2 : evt.clientX, y: r ? r.bottom : evt.clientY })
}
const status = computed(() => (props.data.result ? resultStatusView(props.data.result) : null))
// DE-3: a dry run's block executed nothing: its stripe is the info hue (or the warning one when it would be refused),
// never the green of a block that ran. The `st-ok` class stays, so the stripe rule below reads both.
const dryClass = computed(() => {
	const r = props.data.result
	if (!isDryRunResult(r)) return ""
	return dryRunResultRefused(r) ? "st-dry-refused" : "st-dry"
})
// D34: "Re-run attempt N" once an interrupted block was run again (R18 `attempt`).
const attempt = computed(() => attemptText(props.data.result?.attempt))
// A change block awaiting approval shows the inputs the run recorded (what Approve runs), not the
// canvas bindings, which stay editable after launch.
const launched = computed(() => launchedInputs(props.data.result))
const launchedNote = computed(() =>
	props.data.result?.status === "awaiting_approval" ? "Inputs as launched: what Approve runs" : "Inputs as launched"
)
// A reopened run carries its results but not the bindings it ran with (until D08): rather than
// claiming every input is "not set", the card says the inputs were not kept.
const showInputs = computed(
	() =>
		!!launched.value ||
		!(props.data.result && !Object.keys(props.data.bindings || {}).length && (props.data.def.inputs || []).length)
)
const effectiveBindings = computed(() => launched.value ?? props.data.bindings ?? {})
const identifier = computed(() =>
	cardIdentifier(props.data.def, effectiveBindings.value, props.data.result, labels.value, runEntities.value, {
		stored: showInputs.value
	})
)
const playbookName = computed(() => {
	const id = identifier.value
	if (props.data.def.type !== "subplaybook" || !id || id.kind !== "literal") return ""
	return own(props.playbookNames ?? {}, id.text) ?? ""
})
// The card subtitle: the app the block belongs to, and the action/artifact/playbook it runs (D09).
const sub = computed(() => blockSubtitle(props.data.def, effectiveBindings.value, { playbookNames: props.playbookNames }))
// DE-7: a fixed choice reads by its label ("is greater than"), never its raw key; the stored value is unchanged
const inputs = computed(() =>
	labelSelectRows(props.data.def, inputRows(props.data.def, effectiveBindings.value, labels.value, runEntities.value), effectiveBindings.value)
)
// DE-7: a logic block's sentence; none when a reopened run kept no inputs (a Join has none to keep)
const sentence = computed(() =>
	showInputs.value || props.data.def.type === "join"
		? sentenceForNode(props.data.def, effectiveBindings.value, props.data.result, labels.value, runEntities.value)
		: null
)
const badges = computed(() => blockBadges(props.data.def, props.data.foreach, labels.value))
// RB-7D: a dry run's indicator lookup says it is one of the run's lookups (each item one, for a loop), right after the
// egress badge (appended when there is none). Built without cutting the list: every badge is kept.
const cardBadges = computed(() => {
	const extra = lookupBudgetBadge(props.data.result, !!props.data.foreach)
	if (!extra) return badges.value
	const out: Badge[] = []
	let placed = false
	for (const b of badges.value) {
		out.push(b)
		if (!placed && b.key === "egress") {
			out.push(extra)
			placed = true
		}
	}
	if (!placed) out.push(extra)
	return out
})
// RB-7D: a (non-Shuffle) loop that stopped on an answer every later item would get too (the server's `data.stopped`)
const loopStop = computed(() => loopStopView(props.data.def.type, props.data.result, props.data.def.egress ?? null))
// RB-29D: the stored result was cut to its size limit: the server's fixed note and the limit, one line, whole
const resultCut = computed(() => resultCutLine(props.data.result?.data))
// RB-28D: the open run can no longer be read by this analyst (read defensively: a card mounted outside the builder,
// a spec's, has no context). Its awaiting blocks then offer their last result, never a decision that is gone.
const builder = inject(BuilderKey, null)
const runGone = computed(() => !!builder?.runUnavailableNotice?.value)
// DE-5: the footer button for this block's result (none before the run reaches it).
const action = computed(() => cardAction(props.data.result, { runGone: runGone.value }))
// The button's accessible name: its visible label first (WCAG 2.5.3), then the block it is for, so a run's many
// "View results" buttons can be told apart (2.4.6).
const actionAriaLabel = computed(() => (action.value ? `${action.value.label}: ${props.data.name || props.data.def.label}` : ""))
function onAction() {
	const a = action.value
	if (!a) return
	if (a.pane === "left") emit("open-config", props.id)
	else emit("view-results", props.id)
}
const resultIsError = computed(() => !!props.data.result && props.data.result.status === "error" && !!props.data.result.error)
const resultText = computed(() => {
	const r = props.data.result
	if (!r) return ""
	if (resultIsError.value) return r.error || ""
	// RB-10D: a denied or withdrawn block's reason, the decider's own words (as text, never the error tone)
	const reason = decisionReasonOf(r)
	if (reason) return `${r.summary || ""}${r.summary ? " · " : ""}${REASON_LABEL}: ${reason}`
	return r.summary || ""
})

// D22: the badge's tooltip, one line per issue (code: message, the input and any sub-playbook block). All
// untrusted text, shown through visibleText (a hidden character becomes a ⟨U+XXXX⟩ marker).
const issueTitle = computed(() =>
	(props.issue?.items ?? [])
		.map(i => {
			let line = `${visibleText(i.code)}: ${visibleText(i.message)}`
			if (i.input) line += ` (input ${visibleText(i.inputLabel ?? i.input)})`
			if (i.inner) line += ` (inside ${visibleText(i.inner)})`
			return line
		})
		.join("\n")
)

// Any text on the card that carries a hidden character gets a warning line, besides its markers.
const hiddenChars = computed(() =>
	[
		...(props.issue?.items ?? []).flatMap(i => [i.code, i.message, i.input, i.inputLabel, i.inner]),
		props.data.def.label,
		props.data.name,
		props.data.notes,
		sub.value.app,
		sub.value.action,
		identifier.value?.text,
		playbookName.value,
		resultText.value,
		resultCut.value,
		loopStop.value?.text,
		...(mayNotRun.value ?? []),
		...inputs.value.rows.flatMap(r => [r.label, r.text, r.value]),
		...(sentence.value?.parts.map(p => p.text) ?? []),
		...cardBadges.value.map(b => b.word),
		// the egress badge marks its destinations' hidden characters, so check the names as the backend sent them
		...(props.data.def.egress_to ?? [])
	].some(hasHiddenChars)
)

function isCollapsed(key: string, text: string): boolean {
	return needsCollapse(text) && !open.value[key]
}

function toggle(key: string) {
	open.value = { ...open.value, [key]: !open.value[key] }
}
</script>

<style scoped lang="scss">
.pb-node {
	--cat: var(--rb-cat-investigate);
	--cat-ink: var(--rb-ink-info);
	--st: transparent;
	/* D22: positioned and isolated, so the issue ring (::after, z-index -1) paints under the handles and "+" */
	position: relative;
	isolation: isolate;
	width: max-content;
	min-width: 264px;
	max-width: 360px;
	padding: 12px;
	border-radius: 10px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	border: 1px solid var(--rb-line);
	box-shadow:
		inset 0 3px 0 var(--cat),
		inset 4px 0 0 var(--st),
		var(--rb-card-shadow);
	font-size: 13px;
	line-height: 1.45;
	display: flex;
	flex-direction: column;
	gap: 8px;

	&.cat-investigate {
		--cat: var(--rb-cat-investigate);
		--cat-ink: var(--rb-ink-info);
	}
	&.cat-write {
		--cat: var(--rb-cat-write);
		--cat-ink: var(--rb-ink-primary);
	}
	&.cat-change {
		--cat: var(--rb-cat-change);
		--cat-ink: var(--rb-ink-error);
	}
	&.cat-logic {
		--cat: var(--rb-cat-logic);
		--cat-ink: var(--rb-ink-extra2);
	}
	&.cat-prompt {
		--cat: var(--rb-cat-prompt);
		--cat-ink: var(--rb-ink-warning);
	}
	&.cat-playbook {
		--cat: var(--rb-cat-playbook);
		--cat-ink: var(--rb-fg-2);
	}

	&.st-pending {
		--st: color-mix(in srgb, var(--rb-fg-3) 60%, transparent);
	}
	&.st-running {
		--st: var(--info-color);
	}
	&.st-ok {
		--st: var(--success-color);
	}
	/* DE-3: a dry run's "Would run" block is never green: info, or warning when it would be refused */
	&.st-ok.st-dry {
		--st: var(--info-color);
	}
	&.st-ok.st-dry-refused {
		--st: var(--warning-color);
	}
	&.st-error {
		--st: var(--error-color);
		border-color: var(--error-color);
	}
	&.st-awaiting_approval {
		--st: var(--warning-color);
		border: 1px dashed var(--warning-color);
	}
	&.st-awaiting_prompt {
		--st: var(--warning-color);
	}
	&.st-empty,
	&.st-denied,
	&.st-blocked,
	&.st-expired,
	&.st-withdrawn,
	&.st-cancelled,
	&.st-dismissed {
		--st: var(--rb-fg-3);
	}
	/* D34: interrupted (R18): it may have run; a person settles it */
	&.st-interrupted {
		--st: var(--warning-color);
		border: 1px dashed var(--warning-color);
	}
	&.st-skipped {
		--st: var(--rb-fg-3);
		opacity: 0.55;
	}
	&.selected {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}

	/* D22: a live server validation issue rings the card outside the selection outline: solid red for an
	   error, dashed amber for a warning (a pseudo-element, so the pulse and the shadows never touch it) */
	&.iss-error {
		--ring: var(--error-color);
	}
	&.iss-warning {
		--ring: var(--rb-ink-warning);
	}
	&.iss-error::after,
	&.iss-warning::after {
		content: "";
		position: absolute;
		inset: calc(-6px * var(--rb-ov, 1));
		border-radius: 14px;
		border: calc(2px * var(--rb-ov, 1)) solid var(--ring);
		pointer-events: none;
		z-index: -1;
	}
	&.iss-warning::after {
		border-style: dashed;
	}
}
.pb-issue {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	flex-shrink: 0;
	margin-top: 4px;
	padding: 1px 8px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
}

.pb-head {
	display: flex;
	align-items: flex-start;
	gap: 8px;
}
.pb-tile {
	display: flex;
	align-items: center;
	justify-content: center;
	flex-shrink: 0;
	width: 30px;
	height: 30px;
	border-radius: 7px;
	color: var(--cat-ink);
	background: color-mix(in srgb, var(--cat) var(--rb-tint), transparent);
}
.pb-head-text {
	flex: 1;
	min-width: 0;
	display: flex;
	flex-direction: column;
	gap: 1px;
	padding-top: 3px;
}
.pb-title {
	min-width: 0;
	overflow-wrap: anywhere;
	/* D12 overview, DE-8: the name grows so it stays readable as the card shrinks; a real font size (it takes room and
	   wraps inside the card), never a transform that paints over the next card; 1 at normal zoom */
	font-size: calc(13px * var(--rb-ov, 1));
	font-weight: 600;
}
/* DE-8: in the overview the card keeps its full-size width (once measured); a grown name never widens it (its width
   comes from what the full card also holds) and the head's chips wrap under it, so the name has the whole column. At
   scale 1 the head reads exactly as on the full card (chips inline), so the overview is never the taller of the two. */
.pb-node.overview {
	min-width: var(--rb-full-w, 264px);
}
.pb-node.overview.ov-grown .pb-title {
	contain: inline-size;
	line-height: 1.25;
}
.pb-node.overview.ov-grown .pb-head {
	flex-wrap: wrap;
}
.pb-node.overview.ov-grown .pb-head-text {
	flex-basis: calc(100% - 38px);
}
.pb-sentence {
	min-width: 0;
	font-size: 12px;
	color: var(--rb-fg);
	overflow-wrap: anywhere;
}
.pb-ov-inputs {
	padding-top: 2px;
}
.pb-subtitle {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	color: var(--rb-fg-2);
}
.pb-note {
	display: inline-flex;
	flex-shrink: 0;
	margin-top: 4px;
	color: var(--rb-fg-2);
}
.pb-status {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	flex-shrink: 0;
	margin-top: 4px;
	padding: 1px 8px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
}

/* SBD-11: a long status word wraps inside its chip rather than squeezing the title */
.pb-status--long {
	flex-shrink: 1;
	min-width: 0;
	max-width: 60%;
	border-radius: 10px;
	overflow-wrap: anywhere;
}
.pb-status-hint {
	margin-top: 4px;
	font-size: 11px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.pb-attempt {
	display: inline-flex;
	align-items: center;
	align-self: flex-start;
	gap: 4px;
	margin-top: 4px;
	padding: 1px 8px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) 12%, transparent);
	overflow-wrap: anywhere;
}
.pb-ident {
	min-width: 0;
	overflow-wrap: anywhere;
	font-family: var(--rb-mono);
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.pb-ident-name {
	display: block;
	font-family: var(--font-family);
	font-size: 12px;
	font-weight: 600;
	color: var(--rb-fg);
}
.pb-ident-note {
	font-family: var(--font-family);
	font-size: 12px;
	color: var(--rb-fg-2);
}
.pb-hidden-warn,
.pb-launched {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11.5px;
	font-weight: 600;
}
.pb-hidden-warn {
	padding: 4px 6px;
	border-radius: 6px;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
}
.pb-launched {
	color: var(--rb-ink-warning);
}
.pb-mnr-text {
	display: flex;
	flex-direction: column;
	gap: 2px;
	min-width: 0;
}
.pb-mnr-reason {
	font-weight: 500;
	overflow-wrap: anywhere;
}
.pb-ident-unset {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-family: var(--font-family);
	font-size: 12px;
	color: var(--rb-ink-warning);
}

.pb-inputs {
	display: flex;
	flex-direction: column;
	gap: 6px;
	padding-top: 8px;
	border-top: 1px solid var(--rb-line);
}
.pb-in {
	display: flex;
	flex-direction: column;
	gap: 1px;
	min-width: 0;
}
.pb-in-label {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.pb-in-val {
	min-width: 0;
	overflow-wrap: anywhere;
	font-family: var(--rb-mono);
	font-size: 12px;
	color: var(--rb-fg);
}
.pb-in-cur {
	color: var(--rb-fg-2);
}
.pb-in-bad {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	color: var(--rb-ink-error);
}
.pb-param-eq {
	color: var(--rb-fg-2);
}
/* a parameter reads NAME = value on one line; a collapsed value keeps its box so the clamp applies */
.pb-param .pb-lit {
	display: inline;
}
.pb-param .pb-lit.pb-collapsed {
	display: inline-block;
	vertical-align: top;
}
.pb-in-opt {
	display: flex;
	flex-direction: column;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11.5px;
	color: var(--rb-ink-primary);
}
.pb-in-opt-label {
	font-weight: 600;
}
.pb-in-warn {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	font-size: 11.5px;
	color: var(--rb-ink-warning);
}
.pb-in-optional {
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.pb-lit {
	display: block;
	min-width: 0;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.pb-collapsed {
	max-height: calc(4 * 1.45em); /* rb-clamp: show-more */
	overflow: hidden; /* rb-clamp: show-more */
	mask-image: linear-gradient(to bottom, #000 70%, transparent);
}
.pb-more {
	align-self: flex-start;
	margin-top: 2px;
	padding: 0;
	border: none;
	background: transparent;
	cursor: pointer;
	font-family: var(--font-family);
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-ink-primary);
	&:hover {
		text-decoration: underline;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
		border-radius: 3px;
	}
}

.pb-badges {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}
.pb-badge {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	padding: 1px 8px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	overflow-wrap: anywhere;
}

.pb-result {
	display: flex;
	flex-direction: column;
	min-width: 0;
	font-size: 12px;
	color: var(--rb-fg-2);
	&.pb-result-err {
		color: var(--rb-ink-error);
	}
}

/* RB-7D: a loop that stopped early: the Stopped chip and the server's reason, whole */
.pb-loop-stop {
	display: flex;
	flex-wrap: wrap;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	.pb-loop-stop-t {
		min-width: 0;
		overflow-wrap: anywhere;
	}
}

.pb-result-cut {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-ink-warning);
	overflow-wrap: anywhere;
	> :first-child {
		flex-shrink: 0;
		margin-top: 2px;
	}
	.pb-result-cut-t {
		min-width: 0;
		overflow-wrap: anywhere;
	}
}

/* DE-5: the card's action button, right-aligned so it never sits under the "+" (centred below, or right in LR) */
.pb-foot {
	display: flex;
	flex-wrap: wrap;
	justify-content: flex-end;
	gap: 4px;
	min-width: 0;
}
.pb-act {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	max-width: 100%;
	padding: 2px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: transparent;
	cursor: pointer;
	font-family: var(--font-family);
	font-size: 11.5px;
	font-weight: 600;
	line-height: 1.45;
	color: var(--rb-ink-primary);
	white-space: normal;
	overflow-wrap: anywhere;
	text-align: left;
	&:hover {
		border-color: var(--primary-color);
		background: var(--rb-hover);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
.pb-act-warning {
	color: var(--rb-ink-warning);
	border-color: color-mix(in srgb, var(--warning-color) 45%, var(--rb-line));
	&:hover {
		border-color: var(--warning-color);
	}
}

.tone-primary {
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
}
.tone-success {
	color: var(--rb-ink-success);
	background: color-mix(in srgb, var(--success-color) var(--rb-tint), transparent);
}
.tone-warning {
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
}
.tone-error {
	color: var(--rb-ink-error);
	background: color-mix(in srgb, var(--error-color) var(--rb-tint), transparent);
}
.tone-info {
	color: var(--rb-ink-info);
	background: color-mix(in srgb, var(--info-color) var(--rb-tint), transparent);
}
.tone-muted {
	color: var(--rb-fg-2);
	background: var(--rb-sunken);
}

.pb-spin {
	animation: pb-spin 1.2s linear infinite;
}
@keyframes pb-spin {
	to {
		transform: rotate(360deg);
	}
}

/* D12: a brief outline pulse when "Go to block" centres this card */
.pb-node.pulsing {
	animation: pb-pulse 1.3s ease-out 1;
}
@keyframes pb-pulse {
	0% {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
		box-shadow:
			inset 0 3px 0 var(--cat),
			inset 4px 0 0 var(--st),
			0 0 0 6px color-mix(in srgb, var(--primary-color) 35%, transparent);
	}
	100% {
		outline: 2px solid transparent;
		outline-offset: 2px;
		box-shadow:
			inset 0 3px 0 var(--cat),
			inset 4px 0 0 var(--st),
			0 0 0 0 transparent;
	}
}

@media (prefers-reduced-motion: reduce) {
	.pb-spin {
		animation: none;
	}
	.pb-node.pulsing {
		animation: none;
	}
}

.pb-handle {
	width: 10px;
	height: 10px;
	background: var(--cat);
	border: 2px solid var(--rb-surface);
}
.pb-handle-true {
	background: var(--rb-branch-true);
}
.pb-handle-false {
	background: var(--rb-branch-false);
}
/* CF-7: the "Run on failure" handle: square (its shape and title say it, not its colour alone) */
.pb-handle-failure {
	background: var(--rb-branch-failure);
	border-radius: 2px;
}
/* a plain / "always" edge leaves here: a subdued, smaller handle so it reads as neutral, not a branch */
.pb-handle-default {
	width: 8px;
	height: 8px;
	background: var(--rb-fg-3);
}

/* the "+" under the card: hidden until the card is hovered, selected or keyboard-focused */
.pb-add {
	/* Beside the source handle, never over it (#1473): centred on the handle it covered the dot, so a hovered block
	   showed the + where you grab to drag a connection, and two existing blocks couldn't be joined from the bottom. */
	position: absolute;
	left: calc(50% + 14px);
	bottom: -11px;
	display: flex;
	align-items: center;
	justify-content: center;
	width: 22px;
	height: 22px;
	padding: 0;
	border-radius: 999px;
	border: 1px solid var(--rb-line);
	background: var(--rb-surface);
	color: var(--rb-fg-2);
	cursor: pointer;
	opacity: 0;
	pointer-events: none;
	box-shadow: var(--rb-card-shadow);
	transition: opacity 0.12s;
	z-index: 3;
	&:hover {
		color: var(--primary-color);
		border-color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
		opacity: 1;
		pointer-events: auto;
	}
}
/* left-to-right: the "+" moves to the card's right edge, where the source handle now faces */
.pb-node.dir-lr .pb-add {
	left: auto;
	bottom: auto;
	right: -11px;
	top: calc(50% + 14px);
}
.pb-node:hover .pb-add,
.pb-node.selected .pb-add {
	opacity: 1;
	pointer-events: auto;
}
</style>
