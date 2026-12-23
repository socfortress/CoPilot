<template>
	<div
		ref="rootEl"
		class="pb-node"
		:class="[
			`cat-${category}`,
			`lod-${level}`,
			data.result ? `st-${data.result.status}` : '',
			dryClass,
			status ? `sb-${status.tone}` : '',
			issue ? (issue.severity === 'warning' ? 'iss-warning' : 'iss-error') : '',
			{ selected, 'pulsing': pulse, compact, overview, 'ov-grown': ovGrown, 'dir-lr': direction === 'LR', 'st-idle': idle },
		]"
		:style="cardStyle"
	>
		<Handle type="target" :position="targetPos" class="pb-handle" />

		<!--
			The head, at every level. Detail: the tile, the name over its app and action, the marks and the status. Compact: the
			same row, grown with the zoom, the line under the name being the run's once there is one. Overview: the tile and the
			status on top, the name large under them.
		-->
		<div class="pb-head">
			<span class="pb-tile"><Icon :name="rbIcon(data.def.icon)" :size="sz.tile" /></span>
			<span class="pb-head-text">
				<span ref="titleEl" class="pb-title"><Breakable :text="data.name || data.def.label" /></span>
				<span v-if="compact && runLine" class="pb-line" :class="`ink-${runLine.tone}`" :title="runLine.title" data-test="pb-line">
					<span v-if="runLine.word" :aria-hidden="status ? 'true' : undefined">{{ runLine.word }}</span>
					<span v-if="runLine.text" class="pb-line-t">{{ runLine.word ? " · " : "" }}{{ visibleText(runLine.text) }}</span>
				</span>
				<span v-else-if="!overview" class="pb-subtitle" :title="subTitle"><Breakable :text="sub.app" /><template v-if="!subTitle"> · <Breakable :text="sub.action" /></template></span>
			</span>
			<span class="pb-marks">
				<span v-if="data.notes" class="pb-note" role="note" :title="visibleText(data.notes)">
					<Icon name="carbon:notebook" :size="sz.mark" />
				</span>
				<span
					v-if="issue"
					class="pb-issue"
					:class="issue.severity === 'warning' ? 'tone-warning' : 'tone-error'"
					role="note"
					:title="issueTitle"
					:aria-label="issueTitle"
				>
					<Icon :name="issue.severity === 'warning' ? 'carbon:warning-alt' : 'carbon:warning-alt-filled'" :size="sz.mark" />
					<span>{{ issue.items.length }}<template v-if="detail"> issue{{ issue.items.length === 1 ? "" : "s" }}</template></span>
				</span>
				<!-- below the Detail level the card's notes are marks: an icon, the words in its title and for a screen reader -->
				<template v-if="!detail">
					<span
						v-if="mayNotRun"
						class="pb-mark tone-warning pb-may-not-run"
						role="note"
						data-test="pb-may-not-run"
						:title="mayNotRunTitle"
						:aria-label="mayNotRunTitle"
					>
						<Icon name="carbon:warning-alt" :size="sz.mark" />
						<span class="pb-sr">{{ MAY_NOT_RUN_WORD }}</span>
					</span>
					<span
						v-if="runsBlocked"
						class="pb-mark tone-warning"
						role="note"
						data-test="pb-runs-blocked"
						:title="visibleText(runsBlocked)"
						:aria-label="visibleText(runsBlocked)"
					>
						<Icon name="carbon:warning-alt-filled" :size="sz.mark" />
					</span>
					<span v-if="hiddenChars" class="pb-mark tone-warning pb-hidden-warn" role="note" :title="HIDDEN_CHARS_WARNING" :aria-label="HIDDEN_CHARS_WARNING">
						<Icon name="carbon:warning-alt-filled" :size="sz.mark" />
					</span>
					<span v-if="attempt" class="pb-mark tone-warning pb-attempt-mark" role="note" :title="attempt" :aria-label="attempt">
						<Icon name="carbon:repeat" :size="sz.mark" />
					</span>
				</template>
				<!-- a block that needs an approval says so before any run reaches it (afterwards its status does) -->
				<span v-if="needsApproval && !data.result" class="pb-lock" role="img" :title="APPROVAL_MARK" :aria-label="APPROVAL_MARK" data-test="pb-lock">
					<Icon name="carbon:locked" :size="sz.lock" />
				</span>
				<!-- the status: its icon in its tone, the word for a screen reader and in the title (shown on the line or the result row) -->
				<span v-if="status" class="pb-status" :class="`tone-${status.tone}`" :title="statusTitle">
					<Icon :name="status.icon" :size="sz.glyph" :class="{ 'pb-spin': data.result?.status === 'running' }" />
					<span class="pb-sr">{{ status.word }}</span>
				</span>
			</span>
		</div>

		<template v-if="detail">
			<!-- what the block does: a logic block's own sentence (DE-7), else its type's description; then what it runs -->
			<div v-if="hasWhat" class="pb-sec pb-what">
				<!-- DE-7: a logic block reads as a sentence (If value is greater than compare); its operands are untrusted text, whole -->
				<div v-if="sentence" class="pb-sentence" data-test="pb-sentence">
					<BlockSentence :sentence size="card" />
				</div>
				<p v-else-if="description" class="pb-desc" data-test="pb-desc">{{ visibleText(description) }}</p>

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

				<div v-if="hiddenChars" class="pb-hidden-warn" role="note">
					<Icon name="carbon:warning-alt-filled" :size="12" />
					<span>{{ HIDDEN_CHARS_WARNING }}</span>
				</div>

				<!-- SH4: Shuffle is refusing this customer's runs (the block can still be placed and configured) -->
				<div v-if="runsBlocked" class="pb-hidden-warn" role="note" data-test="pb-runs-blocked">
					<Icon name="carbon:warning-alt-filled" :size="12" />
					<span>{{ visibleText(runsBlocked) }}</span>
				</div>

				<!-- RB-12D: this block's configuration isn't in place on this deployment (the server's fixed reason, as text): a warning, the run still decides -->
				<div v-if="mayNotRun" class="pb-hidden-warn pb-may-not-run" role="note" data-test="pb-may-not-run">
					<Icon name="carbon:warning-alt" :size="12" />
					<span class="pb-mnr-text">
						<strong>{{ MAY_NOT_RUN_WORD }}</strong>
						<span v-for="(r, i) in mayNotRun" :key="i" class="pb-mnr-reason">{{ visibleText(r) }}</span>
					</span>
				</div>

				<div v-if="cardBadges.length" class="pb-badges">
					<span v-for="b in cardBadges" :key="b.key" class="pb-badge" :class="`tone-${b.tone}`" :data-test="`pb-badge-${b.key}`">
						<Icon :name="b.icon" :size="12" />
						<Breakable :text="b.word" />
					</span>
				</div>
			</div>

			<!-- its inputs, a key and its value per row (a long value takes the row under its key) -->
			<div v-if="showInputs && (inputs.rows.length || inputs.optionalUnset || launched)" class="pb-sec pb-inputs">
				<div v-if="launched" class="pb-launched">
					<Icon name="carbon:locked" :size="12" />
					<span>{{ launchedNote }}</span>
				</div>
				<div v-for="row in inputs.rows" :key="row.name" class="pb-in" :class="{ 'pb-in--wide': wideRow(row) }">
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
			<div v-else-if="!showInputs" class="pb-sec pb-inputs pb-in-optional">Inputs are not stored with a reopened run</div>

			<!--
				The result row, once the run reached the block: the status in words and what it returned, in the status's tone, and
				the card's one action at its right (DE-5, design section 3.4 item 5): "Review approval" or "Answer" open the block's
				decision, anything else "View results". Never an Approve or Deny here.
			-->
			<div v-if="status" class="pb-sec pb-res" :class="`ink-${status.tone}`">
				<div class="pb-res-row">
					<div class="pb-res-text" :class="{ 'pb-res-text--wide': resultText.length > WIDE_RESULT }">
						<span v-if="!saysStatus" class="pb-res-word" aria-hidden="true">{{ status.word }}</span>
						<template v-if="resultText">
							<span v-if="!saysStatus" class="pb-res-dot" aria-hidden="true"> · </span>
							<div class="pb-result" :class="{ 'pb-result-err': resultIsError, 'pb-result-long': needsCollapse(resultText) }">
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
						</template>
					</div>
					<div v-if="action" class="pb-foot" data-test="pb-foot">
						<button
							type="button"
							class="pb-act rbc-btn rbc-btn--ter rbc-btn--s nodrag nopan nokey"
							:class="{ 'pb-act-warning': action.tone === 'warning' }"
							:data-test="`pb-act-${action.kind}`"
							:aria-label="actionAriaLabel"
							@click.stop="onAction"
							@dblclick.stop
						>
							<Icon v-if="action.kind !== 'results'" :name="action.icon" :size="13" />
							<span>{{ action.label }}</span>
							<Icon v-if="action.kind === 'results'" :name="action.icon" :size="13" />
						</button>
					</div>
				</div>

				<div v-if="attempt" class="pb-attempt">
					<Icon name="carbon:repeat" :size="12" />
					<span>{{ attempt }}</span>
				</div>
				<!-- SBD-11: what the status word can't say (fixed CoPilot text), e.g. a dry run that didn't check a Shuffle block -->
				<div v-if="status.hint" class="pb-status-hint" data-test="pb-status-hint">{{ status.hint }}</div>

				<!-- RB-29D: the stored result was cut to its size limit (nothing is cut further here; the Data pane says what) -->
				<div v-if="resultCut" class="pb-result-cut" role="note" data-test="pb-result-cut">
					<Icon name="carbon:warning-alt" :size="12" />
					<span class="pb-result-cut-t">{{ visibleText(resultCut) }}</span>
				</div>

				<!-- RB-7D: a (non-Shuffle) loop that stopped early: why, with the server's fixed reason (untrusted text, whole) -->
				<div v-if="loopStop" class="pb-loop-stop" role="note" data-test="pb-loop-stop">
					<StatusChip :view="loopStop.view" />
					<span class="pb-loop-stop-t">{{ visibleText(loopStop.text) }}</span>
				</div>
			</div>
		</template>

		<!--
			A Decision has three source handles: a default (centre) for a plain / "always" edge, plus the named
			true and false handles. The default is rendered FIRST so a branch-less edge (sourceHandle undefined)
			attaches here — Vue Flow resolves a null handle id to the first source handle — instead of borrowing
			the True handle and reading as the True branch. Every other block has one handle.
			CF-7: a block that can fail also has a red "failure" handle on its side (right for top-to-bottom, bottom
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
			<Icon name="carbon:add" :size="sz.add" />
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
import { canvasScale, cardLevel, compactScale, fitOverviewScale, overviewNameScale } from "./overlap"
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
		/** The canvas zoom: the card's level of detail follows it (overlap.cardLevel: Detail, Compact, Overview). */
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
// The card's level of detail follows the canvas zoom (overlap.cardLevel). Detail (90% and above) is the whole card: what
// the block does, its inputs, its result and action. Compact (50% to 90%) is one row: the tile, the name with one line
// under it, the status; every size is multiplied by --rb-ov (overlap.compactScale: 1 / zoom, at most 1.5), so the
// row reads on screen as it does at 100%. Overview (below 50%) is the tile and the status over the name, which
// grows by --rb-ov (overlap.overviewNameScale: at most 2.2, within 3 lines). DE-8: the growth is a layout-affecting
// font size, never a transform, so text wraps inside its card instead of painting over the next one, and nothing is
// clamped. --rb-ov is 1 at the Detail level (no-op); --rb-k grows the card's own lines (border, corners, ports, the
// "+") with the zoom alone (overlap.canvasScale).
const level = computed(() => cardLevel(props.zoom))
const detail = computed(() => level.value === "detail")
const compact = computed(() => level.value === "compact")
const overview = computed(() => level.value === "overview")
const runsBlocked = computed(() => (isShuffleType(props.data.def.type) && props.shuffleRunsBlocked ? props.shuffleRunsBlocked : ""))
// RB-12D: the block's type isn't available on this deployment, or a `block_unavailable` warning names it
const mayNotRun = computed(() => blockMayNotRun(props.data.def, props.issue))
const mayNotRunTitle = computed(() => [MAY_NOT_RUN_WORD, ...(mayNotRun.value ?? []).map(r => visibleText(r))].join("\n"))
// DE-8: a card below the Detail level is never taller or wider than its Detail card, the box the layout and the
// overlap resolver space cards by. Its width is the same at every level; the card keeps its last Detail height
// (measured whenever it lays out at that level, the builder's settle measurement at a lower zoom included) and below
// that level its scale is fitted down until the card's height fits under it (overlap.fitOverviewScale).
// The fit runs in onUpdated, before the browser's next paint and resize observation, so no overflowing size is
// ever painted or reported to the layout.
const rootEl = ref<HTMLElement | null>(null)
const titleEl = ref<HTMLElement | null>(null)
const fullBox = ref<{ w: number; h: number } | null>(null)
const fitted = ref<{ base: number; full: number; scale: number } | null>(null)
const nameLength = computed(() => visibleText(props.data.name || props.data.def.label).length)
const ovBase = computed(() => (compact.value ? compactScale(props.zoom) : overviewNameScale(props.zoom, nameLength.value)))
const ovEffective = computed(() => {
	const f = fitted.value
	return f && f.base === ovBase.value && f.full === (fullBox.value?.h ?? 0) ? Math.min(f.scale, ovBase.value) : ovBase.value
})
const ovScale = computed(() => String(ovEffective.value))
const ovGrown = computed(() => overview.value && ovEffective.value > 1)
const cardStyle = computed(() => ({ "--rb-ov": ovScale.value, "--rb-k": String(canvasScale(props.zoom)) }))
// Icons are sized in px (Icon's `size`), so they follow the level's scale here: a Compact row's by --rb-ov, the
// Overview's tile and status by the name's growth (never under their Detail size).
const sz = computed(() => {
	const s = ovEffective.value
	if (compact.value) return { tile: Math.round(15 * s), mark: Math.round(12 * s), lock: Math.round(14 * s), glyph: Math.round(16 * s), add: Math.round(14 * s) }
	if (overview.value) {
		return {
			tile: Math.max(15, Math.round(11 * s)),
			mark: Math.max(12, Math.round(9 * s)),
			lock: Math.max(14, Math.round(11 * s)),
			glyph: Math.max(16, Math.round(14 * s)),
			add: Math.round(14 * canvasScale(props.zoom))
		}
	}
	return { tile: 15, mark: 12, lock: 14, glyph: 16, add: 14 }
})
function measureCard() {
	const el = rootEl.value
	if (!el) return
	const w = el.offsetWidth
	const h = el.offsetHeight
	if (detail.value) {
		if (w > 0 && h > 0 && (fullBox.value?.w !== w || fullBox.value?.h !== h)) fullBox.value = { w, h }
		return
	}
	const scale = ovEffective.value
	if (scale <= 1) return
	// the Overview's height follows its name's; a Compact row grows whole with its scale
	const grows = compact.value ? h : (titleEl.value?.offsetHeight ?? 0)
	const next = fitOverviewScale(scale, h, fullBox.value?.h ?? 0, grows)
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
// What the block does, in its type's own words (the registry's description): shown at the Detail level, unless the
// block has a sentence of its own (a logic block's, below).
const description = computed(() => (typeof props.data.def.description === "string" ? props.data.def.description.trim() : ""))
// The card subtitle: the app the block belongs to, and the action/artifact/playbook it runs (D09).
const sub = computed(() => blockSubtitle(props.data.def, effectiveBindings.value, { playbookNames: props.playbookNames }))
/** The longest "app · action" a Compact row carries under the name; past it the row says the app alone. */
const COMPACT_SUB_MAX = 30
// The Compact row's whole "app · action", as its title, when the row has room for the app only (the action is on the
// Detail card and in the side panel); undefined when the line says both.
const subTitle = computed(() => {
	const whole = `${visibleText(sub.value.app)} · ${visibleText(sub.value.action)}`
	return compact.value && whole.length > COMPACT_SUB_MAX ? whole : undefined
})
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
// A block that waits for an approval before it changes anything: a lock on its head until a run reaches it.
const APPROVAL_MARK = "Needs approval"
const needsApproval = computed(() => badges.value.some(b => b.key === "approval"))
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
// The run on the canvas has not reached this block (Run only: in Build the graph is being edited, never dimmed)
const idle = computed(() => !props.data.result && builder?.canvasReadOnly?.value === true && (builder?.runNodes?.value?.length ?? 0) > 0)
const IDLE_WORD = "Not started"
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

// The status glyph's tooltip: the word, and what the word can't say (SBD-11's hint)
const statusTitle = computed(() => (status.value ? [status.value.word, status.value.hint].filter(Boolean).join("\n") : ""))
/** A result that opens with the status's own words ("Skipped — an upstream condition was not met"): they are said once. */
const saysStatus = computed(() => !!status.value && resultText.value.toLowerCase().startsWith(status.value.word.toLowerCase()))
/** A result longer than this takes the result row's whole width, the card's action under it. */
const WIDE_RESULT = 30
/** The longest result a Compact row carries; a longer one is its title, and on the Detail card and in the Data pane. */
const COMPACT_LINE_MAX = 36
// The Compact row's line under the name once a run is on the canvas. A block that ended well or in an error: its short
// result alone ("3 rows", "Wazuh is not configured"), since the glyph beside it says which (its word is in its title and
// for a screen reader). Anything else, or a result too long for the row: the status in words, then a short result. A dry
// run's result only repeats its status (unless it would be refused), so the word alone; a block the run has not reached says so. Null before any run:
// the line is then the block's app and action.
const runLine = computed<{ word: string; text: string; tone: string; title?: string } | null>(() => {
	const st = status.value
	if (!st) return idle.value ? { word: IDLE_WORD, text: "", tone: "muted" } : null
	const text = resultText.value
	const repeats = saysStatus.value || (isDryRunResult(props.data.result) && !dryRunResultRefused(props.data.result))
	const short = text.length <= COMPACT_LINE_MAX && !text.includes("\n") && !repeats ? text : ""
	const ended = st.tone === "success" || st.tone === "error"
	return { word: short && ended ? "" : st.word, text: short, tone: st.tone, title: text && !short ? visibleText(text) : undefined }
})
/** The most characters a key and its value have side by side; a longer pair, or a value over several lines, is stacked. */
const ROW_CHARS = 32
function wideRow(row: { label: string; text: string; value?: string | null; param?: boolean }): boolean {
	const text = `${row.text}${row.value ? ` = ${row.value}` : ""}`
	return !!row.param || row.label.length + text.length > ROW_CHARS || text.includes("\n")
}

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
		description.value,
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

// The Detail card's "what" section holds the sentence or description, what the block runs, its warnings and its badges
const hasWhat = computed(
	() =>
		!!sentence.value ||
		!!description.value ||
		!!identifier.value ||
		hiddenChars.value ||
		!!runsBlocked.value ||
		!!mayNotRun.value ||
		cardBadges.value.length > 0
)

function isCollapsed(key: string, text: string): boolean {
	return needsCollapse(text) && !open.value[key]
}

function toggle(key: string) {
	open.value = { ...open.value, [key]: !open.value[key] }
}
</script>

<style scoped lang="scss">
/*
	The block card of the Console look: the raised plane, a 1px line, 8px corners, its sections split by hairlines.
	Three levels by canvas zoom (see the script): `lod-detail` (every section), `compact` (the head as one row, grown by
	--rb-ov) and `overview` (the tile and status over the grown name). --rb-k grows the card's own lines with the zoom.
*/
.pb-node {
	--cat: var(--rb-cat-investigate);
	--cat-ink: var(--rb-ink-info);
	/* D22: positioned and isolated, so the issue ring (::after, z-index -1) paints under the handles and "+" */
	position: relative;
	isolation: isolate;
	/* one width for every card at every level (overlap.ts CARD_WIDTH; wider than the board's 248px, so a long name takes two
	   lines at most beside its status): ports line up down a column, and text wraps inside */
	width: 304px;
	border-radius: calc(var(--rb-r) * var(--rb-k, 1));
	/* the raised plane: --rb-surface and --rb-raise are the same colour */
	background: var(--rb-surface);
	color: var(--rb-fg);
	border: calc(1px * var(--rb-k, 1)) solid var(--rb-line);
	font-size: 13px;
	line-height: 1.35;
	display: flex;
	flex-direction: column;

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

	/* a run's states on the card's line: waiting on a person (or a dry run's refusal) amber, failed red, running info;
	   the status glyph and the words beside it say which, never the colour alone */
	&.sb-warning {
		border-color: color-mix(in srgb, var(--warning-color) 70%, transparent);
	}
	&.sb-error {
		border-color: color-mix(in srgb, var(--error-color) 65%, transparent);
	}
	&.st-running {
		border-color: color-mix(in srgb, var(--info-color) 65%, transparent);
	}
	/* not started (the run has not reached it), pending and skipped: stepped back */
	&.st-idle,
	&.st-pending,
	&.st-skipped {
		opacity: 0.5;
	}
	&.selected {
		border-color: var(--primary-color);
		box-shadow: 0 0 0 calc(3px * var(--rb-k, 1)) color-mix(in srgb, var(--primary-color) 24%, transparent);
	}

	/* D22: a live server validation issue rings the card outside the selection ring: solid red for an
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
		inset: calc(-7px * var(--rb-k, 1));
		border-radius: calc(13px * var(--rb-k, 1));
		border: calc(2px * var(--rb-k, 1)) solid var(--ring);
		pointer-events: none;
		z-index: -1;
	}
	&.iss-warning::after {
		border-style: dashed;
	}
}

/* a section of the Detail card, split from the one above by a hairline */
.pb-sec {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
	padding: 8px 10px;
	border-top: 1px solid var(--rb-hair);
}

/* ---- the head */
.pb-head {
	display: flex;
	align-items: flex-start;
	gap: 8px;
	min-width: 0;
	padding: 9px 10px;
}
.pb-tile {
	display: flex;
	align-items: center;
	justify-content: center;
	flex-shrink: 0;
	width: 24px;
	height: 24px;
	border-radius: var(--rb-rs);
	color: var(--cat-ink);
	background: color-mix(in srgb, var(--cat) 16%, transparent);
}
.pb-head-text {
	flex: 1;
	min-width: 0;
	display: flex;
	flex-direction: column;
	gap: 1px;
}
.pb-title {
	min-width: 0;
	overflow-wrap: anywhere;
	/* D12 overview, DE-8: the name grows so it stays readable as the card shrinks; a real font size (it takes room and
	   wraps inside the card), never a transform that paints over the next card; 1 at normal zoom */
	font-size: calc(13px * var(--rb-ov, 1));
	font-weight: 600;
	line-height: 1.3;
}
.pb-subtitle,
.pb-line {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: calc(11px * var(--rb-ov, 1));
	line-height: 1.3;
	color: var(--rb-fg-2);
}
.pb-line-t {
	white-space: pre-wrap;
}
/* the marks at the head's end: a note, the issues, the approval lock, the status */
.pb-marks {
	display: inline-flex;
	align-items: center;
	flex-shrink: 0;
	gap: calc(6px * var(--rb-ov, 1));
	min-height: 24px;
}
.pb-note,
.pb-mark,
.pb-lock,
.pb-status {
	display: inline-flex;
	align-items: center;
	flex-shrink: 0;
}
.pb-note {
	color: var(--rb-fg-2);
}
.pb-lock {
	color: var(--rb-ink-warning);
}
.pb-issue {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	flex-shrink: 0;
	min-height: calc(18px * var(--rb-ov, 1));
	padding: 0 calc(6px * var(--rb-ov, 1));
	border-radius: var(--rb-rs);
	font-size: calc(11px * var(--rb-ov, 1));
	font-weight: 600;
	line-height: 1.3;
}
/* a mark's words, for a screen reader and a text search of the card; sighted readers get the icon and its title */
.pb-sr {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	padding: 0;
	border: 0;
	clip-path: inset(50%);
	overflow: hidden; /* rb-clip: a visually hidden label, shown as an icon with a title */
	white-space: nowrap; /* rb-nowrap: a visually hidden label */
}

/* ---- Compact: one row, every size grown by --rb-ov so it reads on screen as at 100% */
.pb-node.compact {
	.pb-head {
		align-items: center;
		gap: calc(9px * var(--rb-ov, 1));
		min-height: calc(52px * var(--rb-ov, 1));
		padding: calc(7px * var(--rb-ov, 1)) calc(10px * var(--rb-ov, 1));
	}
	.pb-tile {
		width: calc(24px * var(--rb-ov, 1));
		height: calc(24px * var(--rb-ov, 1));
		border-radius: calc(var(--rb-rs) * var(--rb-ov, 1));
	}
	.pb-head-text {
		gap: 0;
	}
	.pb-marks {
		min-height: 0;
	}
}

/* ---- Overview: the tile and the status on top, the name large under them (DE-8: the card keeps its Detail width) */
.pb-node.overview {
	.pb-head {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		grid-template-areas:
			"tile marks"
			"name name";
		align-items: center;
		gap: 6px 8px;
		padding: 10px 12px;
	}
	.pb-tile {
		grid-area: tile;
		width: max(24px, calc(16px * var(--rb-ov, 1)));
		height: max(24px, calc(16px * var(--rb-ov, 1)));
	}
	.pb-head-text {
		grid-area: name;
	}
	.pb-marks {
		grid-area: marks;
		justify-self: end;
		min-height: 0;
	}
}
.pb-node.overview.ov-grown .pb-title {
	contain: inline-size;
	line-height: 1.15;
}

/* ---- what the block does */
.pb-desc {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12px;
	line-height: 1.4;
	color: var(--rb-fg-2);
}
.pb-sentence {
	min-width: 0;
	font-size: 12px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	:deep(.rb-sent) {
		line-height: 1.4;
		color: var(--rb-fg-2);
	}
}
.pb-ident {
	min-width: 0;
	overflow-wrap: anywhere;
	font-family: var(--rb-mono);
	font-size: 11px;
	color: var(--rb-fg);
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
.pb-ident-unset {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-family: var(--font-family);
	font-size: 12px;
	color: var(--rb-ink-warning);
}
.pb-hidden-warn,
.pb-launched {
	display: flex;
	align-items: flex-start;
	gap: 5px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	font-weight: 600;
	line-height: 1.4;
}
.pb-sec .pb-hidden-warn {
	padding: 5px 7px;
	border-radius: var(--rb-rs);
	border: 1px solid color-mix(in srgb, var(--warning-color) 32%, transparent);
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) 9%, transparent);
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
	min-height: 20px;
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	font-size: 11px;
	font-weight: 500;
	line-height: 1.3;
	overflow-wrap: anywhere;
}

/* ---- its inputs: a key and its value per row */
.pb-inputs {
	gap: 4px;
	font-size: 12px;
}
.pb-in {
	display: grid;
	grid-template-columns: minmax(0, auto) minmax(0, 1fr);
	column-gap: 8px;
	row-gap: 1px;
	align-items: baseline;
	min-width: 0;
	> * {
		grid-column: 1 / -1;
		justify-self: start;
	}
	> .pb-in-label {
		grid-column: 1;
	}
	> .pb-in-val {
		grid-column: 2;
		justify-self: end;
		text-align: right;
	}
}
/* a long value, a parameter and a problem take the whole row under the key */
.pb-in--wide > .pb-in-label,
.pb-in--wide > .pb-in-val {
	grid-column: 1 / -1;
	justify-self: start;
	text-align: left;
}
.pb-in-label {
	min-width: 0;
	overflow-wrap: anywhere;
	color: var(--rb-fg-2);
}
.pb-in-val {
	min-width: 0;
	max-width: 100%;
	overflow-wrap: anywhere;
	font-family: var(--rb-mono);
	font-size: 11px;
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
	font-size: 11px;
	color: var(--rb-ink-primary);
}
.pb-in-opt-label {
	font-weight: 600;
}
.pb-in-warn {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	font-size: 11px;
	color: var(--rb-ink-warning);
}
.pb-in-optional {
	font-size: 11px;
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

/* ---- the result row: the status in words and what the block returned, in the status's tone; the action at its right */
.pb-res {
	font-size: 12px;
	color: var(--rb-fg-2);
}
.pb-res-row {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 6px 8px;
	min-width: 0;
}
.pb-res-text {
	flex: 1 1 96px;
	min-width: 0;
	overflow-wrap: anywhere;
	line-height: 1.4;
}
.pb-res-text--wide {
	flex-basis: 100%;
}
.pb-res-word {
	font-weight: 500;
}
/* a short result reads on the status's line; a long one (collapsed behind Show more) takes its own block under it */
.pb-result {
	display: inline;
	min-width: 0;
	.pb-lit {
		display: inline;
	}
	&.pb-result-long {
		display: flex;
		flex-direction: column;
		.pb-lit {
			display: block;
		}
	}
	&.pb-result-err {
		color: var(--rb-ink-error);
	}
}
.pb-attempt {
	display: inline-flex;
	align-items: center;
	align-self: flex-start;
	gap: 4px;
	min-height: 20px;
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	font-size: 11px;
	font-weight: 500;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	overflow-wrap: anywhere;
}
.pb-status-hint {
	font-size: 11px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}

/* RB-7D: a loop that stopped early: the Stopped chip and the server's reason, whole */
.pb-loop-stop {
	display: flex;
	flex-wrap: wrap;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	font-size: 11px;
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
	font-size: 11px;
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

/* DE-5: the card's action button (console's small tertiary button), at the row's right so it never sits under the "+" */
.pb-foot {
	display: flex;
	flex-wrap: wrap;
	justify-content: flex-end;
	gap: 4px;
	min-width: 0;
	margin-left: auto;
}
.pb-act {
	min-width: 0;
	max-width: 100%;
	flex: 0 1 auto;
	color: var(--rb-fg);
	white-space: normal;
	overflow-wrap: anywhere;
	text-align: left;
}
.pb-act-warning {
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) 14%, transparent);
}

/* tones: the status glyph and the marks are an icon in its ink; the badges and the issue count sit on a tint */
.tone-primary {
	color: var(--rb-ink-primary);
}
.tone-success {
	color: var(--rb-ink-success);
}
.tone-warning {
	color: var(--rb-ink-warning);
}
.tone-error {
	color: var(--rb-ink-error);
}
.tone-info {
	color: var(--rb-ink-info);
}
.tone-muted {
	color: var(--rb-fg-3);
}
.pb-badge,
.pb-issue {
	&.tone-primary {
		background: color-mix(in srgb, var(--primary-color) 14%, transparent);
	}
	&.tone-success {
		background: color-mix(in srgb, var(--success-color) 14%, transparent);
	}
	&.tone-warning {
		background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	}
	&.tone-error {
		background: color-mix(in srgb, var(--error-color) 16%, transparent);
	}
	&.tone-info {
		background: color-mix(in srgb, var(--info-color) 20%, transparent);
	}
	&.tone-muted {
		color: var(--rb-fg-2);
		background: var(--rb-fill);
	}
}
/* the line under a Compact name and the Detail result row take the status's ink */
.ink-success {
	color: var(--rb-ink-success);
}
.ink-warning {
	color: var(--rb-ink-warning);
}
.ink-error {
	color: var(--rb-ink-error);
}
.ink-info {
	color: var(--rb-ink-info);
}
.ink-primary {
	color: var(--rb-ink-primary);
}
.ink-muted {
	color: var(--rb-fg-2);
}

.pb-spin {
	animation: pb-spin 1.2s linear infinite;
}
@keyframes pb-spin {
	to {
		transform: rotate(360deg);
	}
}

/* D12: a brief ring pulse when "Go to block" centres this card */
.pb-node.pulsing {
	animation: pb-pulse 1.3s ease-out 1;
}
@keyframes pb-pulse {
	0% {
		border-color: var(--primary-color);
		box-shadow: 0 0 0 calc(6px * var(--rb-k, 1)) color-mix(in srgb, var(--primary-color) 35%, transparent);
	}
	100% {
		box-shadow: 0 0 0 0 transparent;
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

/* ---- ports: a point on the card's edge, one size at every zoom, so a line always ends on the card (with the ports hidden
   too: Overview); the ring drawn on it, in the edge ink (the primary on a selected card), grows with the zoom and is
   also what the pointer grabs */
.pb-handle {
	--pt: var(--rb-edge);
	width: 1px;
	min-width: 0;
	height: 1px;
	min-height: 0;
	border: none;
	background: transparent;
	&::after {
		content: "";
		position: absolute;
		left: 50%;
		top: 50%;
		box-sizing: border-box;
		width: calc(9px * var(--rb-k, 1));
		height: calc(9px * var(--rb-k, 1));
		border: calc(1.5px * var(--rb-k, 1)) solid var(--pt);
		border-radius: 50%;
		background: var(--rb-body);
		transform: translate(-50%, -50%);
	}
}
.pb-node.selected .pb-handle {
	--pt: var(--primary-color);
}
.pb-node .pb-handle-true {
	--pt: var(--rb-branch-true);
}
.pb-node .pb-handle-false {
	--pt: var(--rb-branch-false);
}
/* CF-7: the "Run on failure" port: red, on the side the flow does not use (its place and its title say it, not its colour alone) */
.pb-node .pb-handle-failure {
	--pt: var(--rb-branch-failure);
}
/* Overview: the ports are not drawn (they stay in place: the connections still start and end on them) */
.pb-node.overview .pb-handle {
	opacity: 0;
}

/* the "+" under the card (a primary disc, clear of the port): hidden until the card is hovered, selected or keyboard-focused */
.pb-add {
	position: absolute;
	left: 50%;
	bottom: calc(-27px * var(--rb-k, 1));
	transform: translateX(-50%);
	display: flex;
	align-items: center;
	justify-content: center;
	width: calc(18px * var(--rb-k, 1));
	height: calc(18px * var(--rb-k, 1));
	padding: 0;
	border-radius: 50%;
	border: none;
	background: var(--primary-color);
	color: var(--rb-on-primary);
	cursor: pointer;
	opacity: 0;
	pointer-events: none;
	transition: opacity 0.12s;
	z-index: 3;
	&:hover {
		background: color-mix(in srgb, var(--primary-color) 88%, #fff);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
		opacity: 1;
		pointer-events: auto;
	}
}
/* left-to-right: the "+" moves to the card's right edge, where the source handle now faces */
.pb-node.dir-lr .pb-add {
	left: auto;
	bottom: auto;
	right: calc(-27px * var(--rb-k, 1));
	top: 50%;
	transform: translateY(-50%);
}
/* while the card is hovered, the gap between it and the disc is part of the card, so the pointer can reach the disc;
   it sits under the port (declared first), which keeps its own pointer */
.pb-node:hover::before {
	content: "";
	position: absolute;
	left: calc(50% - 16px * var(--rb-k, 1));
	top: 100%;
	width: calc(32px * var(--rb-k, 1));
	height: calc(28px * var(--rb-k, 1));
}
.pb-node.dir-lr:hover::before {
	left: 100%;
	top: calc(50% - 16px * var(--rb-k, 1));
	width: calc(28px * var(--rb-k, 1));
	height: calc(32px * var(--rb-k, 1));
}
.pb-node:hover .pb-add,
.pb-node.selected .pb-add {
	opacity: 1;
	pointer-events: auto;
}
</style>
