<template>
	<div class="rb-timeline">
		<div class="rb-timeline-head">
			<span class="rb-timeline-title">
				Run timeline
				<span v-if="simulated" class="rb-tl-sim">Simulated</span>
				<span v-if="simulatedLive" class="rb-tl-sim rb-tl-sim--live">Launched simulated · a change may have run live</span>
			</span>
			<span v-if="totalLabel" class="rb-timeline-total">{{ totalLabel }}</span>
		</div>
		<!-- RB-5 / RB-6: how the run ended when its status word can't say it, with the server's fixed reason -->
		<p v-if="endNotice" class="rb-tl-end" role="status" data-test="timeline-end-notice">
			<StatusChip :view="endNotice.view" />
			<span class="rb-tl-end-t">{{ endNotice.reason }}</span>
		</p>
		<!-- DE-7: one item per row: the row is the select button; a logic block's sentence (which may hold its own
			"Show all" button) sits beside it, never inside a role=button -->
		<div
			v-for="row in rows"
			:key="row.node_id"
			class="rb-tl-item"
			:class="{ 'is-selected': isSelected(row.node_id), 'is-within': !!row.outer && row.outer === selectedId && !isSelected(row.node_id) }"
		>
			<div
				class="rb-tl-row"
				:class="{ 'is-selected': isSelected(row.node_id), 'is-within': !!row.outer && row.outer === selectedId && !isSelected(row.node_id) }"
				:aria-current="isSelected(row.node_id) ? 'true' : undefined"
				role="button"
				tabindex="0"
				@click="$emit('select', row.node_id)"
				@keydown.enter.prevent="$emit('select', row.node_id)"
				@keydown.space.prevent="$emit('select', row.node_id)"
			>
				<span class="rb-tl-dot" :class="[`tone-${row.tone}`, { pulse: row.status === 'running' }]" />
				<span class="rb-tl-name">
					<Breakable :text="row.label" />
					<span v-if="row.ns" class="rb-tl-ns">in: <Breakable :text="row.ns" /></span>
					<span v-if="row.sim" class="rb-tl-sim">Simulated</span>
				</span>
				<span class="rb-tl-track">
					<span
						v-if="row.hasBar"
						class="rb-tl-bar"
						:class="`tone-${row.tone}`"
						:style="{ left: `${row.left}%`, width: `${row.width}%` }"
					/>
					<span v-else class="rb-tl-tick" :class="`tone-${row.tone}`" :style="{ left: `${row.left}%` }" />
				</span>
				<span class="rb-tl-dur" :class="{ muted: !row.durLabel || row.durLabel === 'pending' }">{{ row.durLabel }}</span>
				<span class="rb-tl-note">{{ visibleText(row.note) }}</span>
				<!-- SBD-11: what the status word can't say (fixed CoPilot text) -->
				<span v-if="row.hint" class="rb-tl-hint" data-test="timeline-status-hint">{{ row.hint }}</span>
				<!-- RB-7D: a (non-Shuffle) loop that stopped early: the Stopped chip and the server's reason, whole -->
				<span v-if="row.stop" class="rb-tl-stop" data-test="timeline-loop-stop">
					<StatusChip :view="row.stop.view" />
					<span class="rb-tl-stop-t">{{ visibleText(row.stop.text) }}</span>
				</span>
				<!-- SB-6: a "Recent runs" block's listing at a glance: the server's flags and each run's status (icon and word) -->
				<span v-if="row.runs && (row.runs.rows.length || row.runs.more || row.runs.listingCut || row.runs.dropped > 0)" class="rb-tl-runs" data-test="timeline-shuffle-runs">
					<span v-if="row.runs.more" class="rb-tl-runs-tag" :title="MORE_HINT">{{ MORE_TAG }}</span>
					<span v-if="row.runs.listingCut" class="rb-tl-runs-tag ink-warning" :title="LISTING_CUT_HINT">{{ LISTING_CUT_TAG }}</span>
					<span v-if="row.runs.dropped > 0" class="rb-tl-runs-tag" :title="DROPPED_HINT">{{ droppedTag(row.runs.dropped) }}</span>
					<span
						v-for="r in row.runs.rows"
						:key="r.index"
						class="rb-tl-runs-tag"
						:class="`ink-${r.pill.tone}`"
						:title="visibleText(r.pill.raw)"
					>
						<Icon :name="r.pill.icon" :size="11" />
						Run {{ r.position }}: {{ visibleText(r.pill.word) }}
					</span>
				</span>
			</div>
			<!-- DE-7: a logic block's sentence, as the card reads it (operands whole, each in its own bdi); a click on it
				selects the block as the row does (the keyboard uses the row) -->
			<div v-if="row.sentence" class="rb-tl-sentence" data-test="timeline-sentence" @click="$emit('select', row.node_id)">
				<BlockSentence :sentence="row.sentence" size="row" />
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { BlockSentence as Sentence } from "./blockSentence"
import type { RunEndNotice } from "./blockView"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import BlockSentence from "./BlockSentence.vue"
import { durationText, inFlightLabel, isoMs, isoPrecision, nodeDurationPrecision, own, statusView } from "./blockView"
import Breakable from "./Breakable.vue"
import { decisionReasonOf, REASON_LABEL } from "./decisionReason"
import { loopStopView } from "./loopStop"
import { defaultedInputsOf } from "./nodeIo"
import { isSimulatedNode } from "./runState"
import {
	DROPPED_HINT,
	droppedTag,
	isShuffleRunsType,
	LISTING_CUT_HINT,
	LISTING_CUT_TAG,
	MORE_HINT,
	MORE_TAG,
	shuffleRecentRunsView
} from "./shuffleRuns"
import { isShuffleWaiting } from "./shuffleWaiting"
import StatusChip from "./StatusChip.vue"
import { isExitJoin, namespaceText, outerBlockId, runRowLabel } from "./subplaybookRuns"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	nodes: PlaybookNodeRun[]
	/**
	 * Block names by node id (D09). A sub-playbook's inner row (D24) reads its own name, else its type's label, with
	 * an "in: <block name>" badge (nested ones add their path); the synthetic exit join is not listed unless it is a
	 * block of its own on the canvas (a reopened run).
	 */
	labels?: Record<string, string>
	/** Node-type labels, for blocks with no label of their own. */
	typeLabels?: Record<string, string>
	/** The block selected on the canvas, highlighted here (outline only). */
	selectedId?: string | null
	/**
	 * D24: the inner row a click focused (its sub-playbook block is the one selected): it gets the solid outline, its
	 * siblings the dashed one, so the timeline keeps which inner block the analyst picked.
	 */
	focusId?: string | null
	/**
	 * D26: the run was launched simulated and every change action that ran says it was faked (R11): the head says
	 * so; a block whose own action was faked does too.
	 */
	simulated?: boolean
	/** Launched simulated, but a change action ran without its result saying it was faked: never "Simulated". */
	simulatedLive?: boolean
	/** DE-7: each logic block's sentence by node id (blockSentence.ts), shown under its row; none when absent. */
	sentences?: ReadonlyMap<string, Sentence> | null
	/** RB-5 / RB-6: a failed run's (or a mode-stopped run's) status and fixed reason, shown under the head; none when absent. */
	endNotice?: RunEndNotice | null
}>()

// Clicking (or Enter/Space on) a row selects and centres its block — the two-way sync with the Logs tab.
defineEmits<{ select: [nodeId: string] }>()

function isSelected(id: string): boolean {
	return id === props.selectedId || (!!props.focusId && id === props.focusId && outerBlockId(id) === props.selectedId)
}

// The run's wall-clock span, from the earliest start/finish to the latest — the axis every bar is placed on.
const span = computed(() => {
	const times: number[] = []
	for (const n of props.nodes || []) {
		for (const t of [isoMs(n.started_at), isoMs(n.finished_at)]) {
			if (Number.isFinite(t)) times.push(t)
		}
	}
	if (!times.length) return { t0: 0, width: 0, raw: 0 }
	const t0 = Math.min(...times)
	const t1 = Math.max(...times)
	return { t0, width: Math.max(1, t1 - t0), raw: t1 - t0 }
})

// RB-19: the whole run's span is only as precise as the times it is read from (whole seconds on MySQL).
const spanPrecision = computed(() => isoPrecision(...(props.nodes || []).flatMap(n => [n.started_at, n.finished_at])))
// A block that both started and finished: the run has a measured span, even one inside a single second.
const anyFinished = computed(() => (props.nodes || []).some(n => Number.isFinite(isoMs(n.started_at)) && Number.isFinite(isoMs(n.finished_at))))
// The total: a measured span; at whole-second precision a run that ended within its first second reads "under 1 s"
// (its raw span is 0) rather than showing no total at all.
const totalLabel = computed(() => {
	const { raw } = span.value
	if (raw > 1) return durationText(raw, spanPrecision.value)
	if (anyFinished.value && spanPrecision.value === "s") return durationText(raw, "s")
	return ""
})

const rows = computed(() => {
	const { t0, width } = span.value
	const pct = (t: number) => Math.min(100, Math.max(0, ((t - t0) / width) * 100))
	const labels = props.labels ?? {}
	const shown = (props.nodes || []).filter(n => !(isExitJoin(n) && !own(labels, n.node_id)))
	const built = shown.map((n, i) => {
		const s = isoMs(n.started_at)
		const f = isoMs(n.finished_at)
		let left = 0
		let barWidth = 0
		let hasBar = false
		let durLabel = ""
		if (Number.isFinite(s) && Number.isFinite(f)) {
			left = pct(s)
			barWidth = Math.max(1.5, pct(f) - left)
			hasBar = true
			durLabel = durationText(f - s, nodeDurationPrecision(n))
		} else if (Number.isFinite(s)) {
			// started but not finished yet — a bar running to the end of the current span
			left = pct(s)
			barWidth = Math.max(1.5, 100 - left)
			hasBar = true
			durLabel = inFlightLabel(n.status, n.data)
		} else if (Number.isFinite(f)) {
			// settled without ever running (skipped / blocked / dry-run) — a tick, no duration
			left = pct(f)
			durLabel = ""
		} else {
			durLabel = "pending"
		}
		// Sort key: by start, else finish, else push pending to the end; stable on original order.
		const order = Number.isFinite(s) ? s : Number.isFinite(f) ? f : Number.POSITIVE_INFINITY
		const view = statusView(n.status, n.data, { nodeType: n.node_type })
		const label = runRowLabel(n, labels, props.typeLabels ?? {})
		// the outer sub-playbook block (and nested path) an inner row runs in; built from the namespaced id, never a name
		const ns = namespaceText(n.node_id, labels)
		const outer = outerBlockId(n.node_id)
		// CF-8: the inputs the block ran (or would run) on their default, as the server recorded them
		const defaulted = defaultedInputsOf(n)
		// SB-15: a block waiting for a User Input answer in Shuffle shows the server's own text of why, as an error does
		const detail = n.status === "error" || isShuffleWaiting(n.status, n.data) ? n.error || n.summary : n.summary
		// RB-10D: a denied or withdrawn block's reason, the decider's own words (bound as text)
		const reason = decisionReasonOf(n)
		const note = [view.word, detail, reason ? `${REASON_LABEL}: ${reason}` : "", defaulted.length ? `default used: ${defaulted.join(", ")}` : ""]
			.filter(Boolean)
			.join(" · ")
		// SB-6: only a settled listing (a failed block's error is already the note)
		const runs = isShuffleRunsType(n.node_type) && (n.status === "ok" || n.status === "empty") ? shuffleRecentRunsView(n.data) : null
		const sentence = props.sentences?.get(n.node_id) ?? null
		// RB-7D: a (non-Shuffle) loop that stopped on an answer every later item would get too (the server's `data.stopped`)
		const stop = loopStopView(n.node_type, n)
		return { node_id: n.node_id, status: n.status, label, ns, outer, sim: isSimulatedNode(n), tone: view.tone, note, hint: view.hint ?? "", stop, sentence, runs, left, width: barWidth, hasBar, durLabel, order, i }
	})
	built.sort((a, b) => a.order - b.order || a.i - b.i)
	return built
})
</script>

<style scoped lang="scss">
.rb-timeline {
	font-size: 11px;
}
.rb-tl-end {
	display: flex;
	align-items: flex-start;
	flex-wrap: wrap;
	gap: 6px;
	min-width: 0;
	margin: 0 0 8px;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	.rb-tl-end-t {
		min-width: 0;
		overflow-wrap: anywhere;
	}
}
.rb-timeline-head {
	display: flex;
	align-items: center;
	justify-content: space-between;
	margin-bottom: 6px;
	.rb-timeline-title {
		font-weight: 600;
		color: var(--rb-fg-2);
	}
	.rb-timeline-total {
		font-family: var(--rb-mono);
		color: var(--rb-fg-2);
	}
}
.rb-tl-sim {
	display: inline-block;
	margin-left: 6px;
	padding: 0 6px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	vertical-align: baseline;
	&.rb-tl-sim--live {
		color: var(--rb-ink-error);
		background: color-mix(in srgb, var(--error-color) 12%, transparent);
	}
}
.rb-tl-item {
	border-radius: 6px;
	&:hover {
		background: var(--rb-hover);
	}
	&.is-selected {
		outline: 1px solid var(--primary-color);
		outline-offset: -1px;
	}
	&.is-within {
		outline: 1px dashed var(--primary-color);
		outline-offset: -1px;
	}
}
.rb-tl-row {
	display: grid;
	grid-template-columns: 10px minmax(120px, 40%) 1fr auto;
	align-items: start;
	column-gap: 6px;
	row-gap: 1px;
	padding: 3px 4px;
	border-radius: 6px;
	cursor: pointer;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -2px;
	}
}
.rb-tl-ns {
	display: inline-block;
	margin-left: 6px;
	padding: 0 6px;
	border-radius: 999px;
	font-size: 11px;
	color: var(--rb-fg-2);
	background: color-mix(in srgb, var(--rb-line) 45%, transparent);
	overflow-wrap: anywhere;
	vertical-align: baseline;
}
.rb-tl-dot {
	width: 8px;
	height: 8px;
	margin-top: 4px;
	border-radius: 999px;
	flex-shrink: 0;
}
.rb-tl-name {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12px;
	color: var(--rb-fg);
}
.rb-tl-track {
	position: relative;
	height: 10px;
	margin-top: 4px;
	border-radius: 5px;
	background: color-mix(in srgb, var(--rb-line) 45%, transparent);
	overflow: hidden; /* rb-clip: bar track */
}
.rb-tl-bar {
	position: absolute;
	top: 1px;
	bottom: 1px;
	border-radius: 4px;
	min-width: 2px;
}
.rb-tl-tick {
	position: absolute;
	top: 0;
	bottom: 0;
	width: 2px;
}
.rb-tl-dur {
	text-align: right;
	font-family: var(--rb-mono);
	font-variant-numeric: tabular-nums;
	color: var(--rb-fg-2);
	&.muted {
		color: var(--rb-fg-2);
	}
}
/* DE-7: a logic block's sentence, on its own line under the row, aligned with the name (padding + dot + gap) */
.rb-tl-sentence {
	min-width: 0;
	padding: 0 4px 3px 20px;
	cursor: pointer;
	font-size: 11px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-tl-stop {
	grid-column: 2 / -1;
	display: flex;
	flex-wrap: wrap;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	font-size: 11px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	.rb-tl-stop-t {
		min-width: 0;
		overflow-wrap: anywhere;
	}
}
.rb-tl-hint {
	grid-column: 2 / -1;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	font-style: italic;
	color: var(--rb-fg-2);
}
.rb-tl-note {
	grid-column: 2 / -1;
	min-width: 0;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	font-size: 11px;
	color: var(--rb-fg-2);
}
/* SB-6: a "Recent runs" block's flags and run statuses; ink colours only (the tone-* classes below are backgrounds) */
.rb-tl-runs {
	grid-column: 2 / -1;
	display: flex;
	flex-wrap: wrap;
	gap: 3px 5px;
	min-width: 0;
}
.rb-tl-runs-tag {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	padding: 0 6px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg-2);
	background: color-mix(in srgb, var(--rb-line) 45%, transparent);
	overflow-wrap: anywhere;
	&.ink-success { color: var(--rb-ink-success); }
	&.ink-error { color: var(--rb-ink-error); }
	&.ink-warning { color: var(--rb-ink-warning); }
}
/* status hues, shared with the block cards' status chips (blockView statusView tones; a dry run's ok is tone-info, DE-3) */
.tone-success {
	background: var(--success-color);
}
.tone-info,
.tone-primary {
	background: var(--info-color);
}
.tone-warning {
	background: var(--warning-color);
}
.tone-error {
	background: var(--error-color);
}
.tone-muted {
	background: var(--rb-fg-3);
}
.rb-tl-dot.pulse {
	animation: rb-tl-pulse 1s ease-in-out infinite;
}
@keyframes rb-tl-pulse {
	0%,
	100% {
		opacity: 1;
	}
	50% {
		opacity: 0.35;
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-tl-dot.pulse {
		animation: none;
	}
}
</style>
