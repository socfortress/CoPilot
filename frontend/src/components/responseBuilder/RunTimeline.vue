<template>
	<div class="rb-timeline">
		<div class="rbc-row rbc-row--head rb-timeline-head">
			<span class="rbc-lb rb-timeline-title">Timeline</span>
			<span v-if="simulated" class="rbc-tag rbc-tag--warn rb-tl-sim">Simulated</span>
			<span v-if="simulatedLive" class="rbc-tag rbc-tag--err rb-tl-sim rb-tl-sim--live">Launched simulated · a change may have run live</span>
			<span class="rbc-x" />
			<!-- how far the run is, and how long it took (the span from its first start to its last finish) -->
			<span v-if="progress.total" class="rb-timeline-progress" data-test="timeline-progress">{{ progress.done }} of {{ progress.total }} done</span>
			<span v-if="totalLabel" class="rb-timeline-total" title="From the first block's start to the last block's end">{{ totalLabel }}</span>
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
			:class="{ 'is-selected': isSelected(row.node_id), 'is-within': !!row.outer && row.outer === selectedId && !isSelected(row.node_id), 'is-idle': row.idle }"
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
				<!-- the state's glyph; its word leads the line under the name, so the state is never a colour alone -->
				<span class="rb-tl-dot" :class="[`tone-${row.tone}`, { pulse: row.status === 'running', 'is-hollow': !row.glyph }]">
					<Icon v-if="row.glyph" :name="row.glyph" :size="15" />
				</span>
				<span class="rb-tl-body">
					<span class="rb-tl-name">
						<Breakable :text="row.label" />
						<span v-if="row.ns" class="rb-tl-ns">in: <Breakable :text="row.ns" /></span>
						<span v-if="row.sim" class="rbc-tag rbc-tag--warn rb-tl-sim">Simulated</span>
					</span>
					<span class="rb-tl-note" :class="`tone-${row.tone}`">{{ visibleText(row.note) }}</span>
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
				</span>
				<span v-if="row.durLabel" class="rb-tl-dur">{{ row.durLabel }}</span>
				<!-- when the block ran within the run, on one axis for every row (a tick for one that ended without running);
					the words above say the same, so it is left out of the accessible name -->
				<span v-if="row.bar" class="rb-tl-track" :class="`tone-${row.tone}`" :title="row.bar.title" aria-hidden="true" data-test="timeline-bar">
					<span class="rb-tl-bar" :class="{ 'is-tick': row.bar.tick }" :style="{ left: `${row.bar.left}%`, width: row.bar.tick ? undefined : `${row.bar.width}%` }" />
				</span>
			</div>
			<!-- DE-7: a logic block's sentence, as the card reads it (operands whole, each in its own bdi); a click on it
				selects the block as the row does (the keyboard uses the row) -->
			<div v-if="row.sentence" class="rb-tl-sentence" data-test="timeline-sentence" @click="$emit('select', row.node_id)">
				<BlockSentence :sentence="row.sentence" size="row" />
			</div>
			<!-- what the row's block needs from a person (its approval, prompt or recovery card), under its row; a waiting
				one names the block itself, so it stands in the row's place, and a click on its text selects the block -->
			<div class="rb-tl-after" data-test="timeline-after" @click="onCardClick($event, row.node_id)">
				<slot name="after" :node-id="row.node_id" />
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
const emit = defineEmits<{ select: [nodeId: string] }>()

/** A click on a card's text selects its block, as its row does; one on a control inside it, or that ends a text selection, doesn't. */
function onCardClick(e: MouseEvent, id: string) {
	const target = e.target as Element | null
	if (target?.closest("button, a, input, textarea, select, summary, label, [role='button']")) return
	if (window.getSelection()?.toString()) return
	emit("select", id)
}

function isSelected(id: string): boolean {
	return id === props.selectedId || (!!props.focusId && id === props.focusId && outerBlockId(id) === props.selectedId)
}

// The run's wall-clock span, from the earliest start/finish to the latest: the axis every bar is placed on.
const span = computed(() => {
	const times: number[] = []
	for (const n of props.nodes || []) {
		for (const t of [isoMs(n.started_at), isoMs(n.finished_at)]) {
			if (Number.isFinite(t)) times.push(t)
		}
	}
	const t0 = times.length ? Math.min(...times) : 0
	return { t0, raw: times.length ? Math.max(...times) - t0 : 0 }
})

// RB-19: the whole run's span is only as precise as the times it is read from (whole seconds on MySQL).
const spanPrecision = computed(() => isoPrecision(...(props.nodes || []).flatMap(n => [n.started_at, n.finished_at])))

// The shortest bar drawn, in % of the axis: a block that took next to nothing still shows
const MIN_BAR = 1.5

/**
 * A row's bar: from its start to its finish, or to the end of the axis while it is under way; a tick at its finish for a
 * block that ended without running (skipped, not taken). None for a block with no time of its own, nor when every time
 * of the run is the same (all within one second, where only whole seconds are kept): there is no axis to place it on.
 */
function barOf(s: number, f: number, durLabel: string): { left: number; width: number; tick: boolean; title: string } | null {
	const { t0, raw } = span.value
	const started = Number.isFinite(s)
	if (raw <= 0 || (!started && !Number.isFinite(f))) return null
	const pct = (t: number) => Math.min(100, Math.max(0, ((t - t0) / raw) * 100))
	const after = (t: number) => (t > t0 ? `${durationText(t - t0, spanPrecision.value)} into the run` : "at the start of the run")
	if (!started) return { left: pct(f), width: 0, tick: true, title: `Ended ${after(f)}, without running` }
	const width = Math.max(MIN_BAR, (Number.isFinite(f) ? pct(f) : 100) - pct(s))
	// a short block at the very end keeps its whole bar inside the axis
	return { left: Math.min(pct(s), 100 - width), width, tick: false, title: `Started ${after(s)}${durLabel ? ` · took ${durLabel}` : " · not finished"}` }
}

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

// How many of the run's blocks have settled: one waiting for a person (an approval, an answer, a recovery) or still
// running is not done. The total is the run's blocks, as the top bar counts them (the synthetic exit join left out).
const SETTLED: ReadonlySet<string> = new Set(["ok", "empty", "error", "denied", "blocked", "skipped", "expired", "withdrawn", "cancelled", "dismissed"])
const progress = computed(() => {
	const real = (props.nodes || []).filter(n => !isExitJoin(n))
	return { done: real.filter(n => SETTLED.has(n.status)).length, total: real.length }
})

/** The row's glyph by its tone (design: a filled check, a filled error, a clock); none for a block not started (a hollow dot). */
function glyphOf(tone: string, status: string, icon: string, idle: boolean): string {
	if (idle) return ""
	if (tone === "success") return "carbon:checkmark-filled"
	if (tone === "error") return "carbon:error-filled"
	if (tone === "warning") return "carbon:time"
	if (status === "running") return "carbon:circle-dash"
	return icon
}

/** Whether a waiting or cancelled block's own text already opens with its state ("Waiting for an answer: Isolate it?", "Cancelled with the run"): the state word is then not said twice. */
function saysState(detail: string | null | undefined, n: PlaybookNodeRun, word: string): boolean {
	if (n.status !== "awaiting_approval" && n.status !== "awaiting_prompt" && n.status !== "cancelled") return false
	const text = (detail ?? "").trim().toLowerCase()
	return [word, inFlightLabel(n.status, n.data)].some(w => text.startsWith(w.toLowerCase()))
}

const rows = computed(() => {
	const labels = props.labels ?? {}
	const shown = (props.nodes || []).filter(n => !(isExitJoin(n) && !own(labels, n.node_id)))
	const built = shown.map((n, i) => {
		const s = isoMs(n.started_at)
		const f = isoMs(n.finished_at)
		// only a measured duration: a block not started or in flight says its state in the line under its name
		const durLabel = Number.isFinite(s) && Number.isFinite(f) ? durationText(f - s, nodeDurationPrecision(n)) : ""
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
		const note = [saysState(detail, n, view.word) ? "" : view.word, detail, reason ? `${REASON_LABEL}: ${reason}` : "", defaulted.length ? `default used: ${defaulted.join(", ")}` : ""]
			.filter(Boolean)
			.join(" · ")
		// SB-6: only a settled listing (a failed block's error is already the note)
		const runs = isShuffleRunsType(n.node_type) && (n.status === "ok" || n.status === "empty") ? shuffleRecentRunsView(n.data) : null
		const sentence = props.sentences?.get(n.node_id) ?? null
		// RB-7D: a (non-Shuffle) loop that stopped on an answer every later item would get too (the server's `data.stopped`)
		const stop = loopStopView(n.node_type, n)
		// not started: neither a start nor a finish, and no state of its own to show
		const idle = n.status === "pending" && !Number.isFinite(s) && !Number.isFinite(f)
		const glyph = glyphOf(view.tone, n.status, view.icon, idle)
		return { node_id: n.node_id, status: n.status, label, ns, outer, sim: isSimulatedNode(n), tone: view.tone, glyph, idle, note, hint: view.hint ?? "", stop, sentence, runs, durLabel, bar: barOf(s, f, durLabel), order, i }
	})
	built.sort((a, b) => a.order - b.order || a.i - b.i)
	return built
})
</script>

<style scoped lang="scss">
.rb-timeline { min-width: 0; font-size: 13px; }
.rb-timeline-head { flex-wrap: wrap; }
.rb-timeline-progress { font-size: 11px; color: var(--rb-fg-2); font-variant-numeric: tabular-nums; }
.rb-timeline-total { font: 400 11px/1.3 var(--rb-mono); color: var(--rb-fg-3); }
.rb-tl-end {
	display: flex; align-items: flex-start; flex-wrap: wrap; gap: 6px; min-width: 0; margin: 0; padding: 8px 12px;
	border-bottom: 1px solid var(--rb-hair); font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); overflow-wrap: anywhere;
	.rb-tl-end-t { min-width: 0; overflow-wrap: anywhere; }
}
/* one block of the run: its row, then what it needs from a person */
.rb-tl-item {
	border-bottom: 1px solid var(--rb-hair);
	&.is-selected { background: color-mix(in srgb, var(--primary-color) 9%, transparent); }
	/* D24: an inner block of the selected sub-playbook block */
	&.is-within { box-shadow: inset 2px 0 0 color-mix(in srgb, var(--primary-color) 55%, transparent); }
	&.is-idle .rb-tl-name { color: var(--rb-fg-2); }
}
.rb-tl-row {
	min-height: 34px; padding: 6px 12px; display: flex; flex-wrap: wrap; align-items: flex-start; gap: 4px 8px; cursor: pointer;
	&:hover { background: var(--rb-fill); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
	&.is-selected .rb-tl-name { font-weight: 600; }
}
/* the state glyph: 15px, on the name's first line */
.rb-tl-dot {
	display: inline-flex; align-items: center; justify-content: center; flex: none; width: 15px; height: 18px; color: var(--rb-fg-3);
	&.is-hollow::before { content: ""; width: 8px; height: 8px; border-radius: 50%; box-shadow: inset 0 0 0 1.5px var(--rb-fg-3); }
	/* status hues, shared with the block cards' status chips (blockView statusView tones; a dry run's ok is tone-info, DE-3) */
	&.tone-success { color: var(--success-color); }
	&.tone-info, &.tone-primary { color: var(--rb-ink-info); }
	/* the warning hue is too faint on a light surface: its ink (mixed toward the text colour) reads in both modes */
	&.tone-warning { color: var(--rb-ink-warning); }
	&.tone-error { color: var(--error-color); }
	&.tone-muted { color: var(--rb-fg-3); }
	&.pulse { animation: rb-tl-pulse 1s ease-in-out infinite; }
}
/* board A5: a block waiting for an approval or an answer is its card alone (name, countdown, what it waits for). Its row
   stays for the keyboard and screen readers, and shows while it has the keyboard's focus. */
.rb-tl-item:has(:deep(.rb-decisions > .rb-approval .rb-approval-head:not(.is-ended)), :deep(.rb-decisions > .rb-prompt .rb-prompt-head)) {
	position: relative;
	> .rb-tl-row:not(:focus-visible) {
		position: absolute; width: 1px; height: 1px; min-height: 0; margin: -1px; padding: 0;
		overflow: hidden; /* rb-clip: sr-only, the card right below shows the same name and state */
		clip-path: inset(50%); /* rb-clip: sr-only */
	}
}
.rb-tl-body { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.rb-tl-name { display: flex; align-items: baseline; flex-wrap: wrap; gap: 2px 6px; min-width: 0; overflow-wrap: anywhere; line-height: 18px; color: var(--rb-fg); > * { min-width: 0; } }
.rb-tl-ns {
	padding: 0 6px; border-radius: var(--rb-rs); font-size: 11px; font-weight: 500; color: var(--rb-fg-2); background: var(--rb-fill); overflow-wrap: anywhere;
}
.rb-tl-note {
	min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; font-size: 11px; line-height: 1.4; color: var(--rb-fg-2);
	&.tone-error { color: var(--rb-ink-error); }
	&.tone-warning { color: var(--rb-ink-warning); }
}
.rb-tl-hint { min-width: 0; overflow-wrap: anywhere; font-size: 11px; font-style: italic; color: var(--rb-fg-2); }
.rb-tl-stop {
	display: flex; flex-wrap: wrap; align-items: flex-start; gap: 4px; min-width: 0; font-size: 11px; color: var(--rb-fg-2); overflow-wrap: anywhere;
	.rb-tl-stop-t { min-width: 0; overflow-wrap: anywhere; }
}
/* SB-6: a "Recent runs" block's flags and run statuses; ink colours only */
.rb-tl-runs { display: flex; flex-wrap: wrap; gap: 3px 5px; min-width: 0; }
.rb-tl-runs-tag {
	display: inline-flex; align-items: center; gap: 3px; padding: 1px 6px; border-radius: var(--rb-rs); font-size: 11px; font-weight: 500;
	color: var(--rb-fg-2); background: var(--rb-fill); overflow-wrap: anywhere;
	&.ink-success { color: var(--rb-ink-success); }
	&.ink-error { color: var(--rb-ink-error); }
	&.ink-warning { color: var(--rb-ink-warning); }
}
/* the block's duration */
.rb-tl-dur {
	flex: none; max-width: 45%; font: 400 11px/18px var(--rb-mono); font-variant-numeric: tabular-nums; color: var(--rb-fg-3); text-align: right;
	white-space: nowrap; /* rb-nowrap: a short duration */
}
/* when the block ran within the run: a line of its own under the row's text, as wide on every row (aligned with the name:
   glyph + gap), so the bars read against each other */
.rb-tl-track {
	position: relative; flex: 0 0 calc(100% - 23px); height: 3px; margin: 2px 0 2px 23px; border-radius: 2px; background: var(--rb-hair); color: var(--rb-fg-3);
	&.tone-success { color: var(--success-color); }
	&.tone-info, &.tone-primary { color: var(--rb-ink-info); }
	&.tone-warning { color: var(--rb-ink-warning); }
	&.tone-error { color: var(--error-color); }
}
.rb-tl-bar {
	position: absolute; top: 0; bottom: 0; border-radius: 2px; background: currentColor;
	&.is-tick { top: -2px; bottom: -2px; width: 2px; margin-left: -1px; }
}
/* DE-7: a logic block's sentence, on its own line under the row, aligned with the name (padding + glyph + gap) */
.rb-tl-sentence { min-width: 0; padding: 0 12px 6px 35px; cursor: pointer; font-size: 11px; color: var(--rb-fg-2); overflow-wrap: anywhere; }
@keyframes rb-tl-pulse {
	0%, 100% { opacity: 1; }
	50% { opacity: 0.35; }
}
@media (prefers-reduced-motion: reduce) {
	.rb-tl-dot.pulse { animation: none; }
}
</style>
