<template>
	<section
		v-if="view.status || executionId || view.steps.length || record || outcome || checked || abort || waiting || stopped || view.resultTruncated"
		class="rb-shuffle-run"
		aria-label="Shuffle run"
	>
		<div class="rb-shuffle-run-head">
			<span class="rb-shuffle-run-title">
				<Icon name="carbon:flow-connection" :size="13" />
				Shuffle run
			</span>
			<span v-if="view.status" class="rb-shuffle-run-status" :class="`tone-${tone(view.status)}`">{{ visibleText(view.status) }}</span>
		</div>
		<!-- SB-15: parked at a User Input step in Shuffle (a write or change), or a read stopped at one: icon plus word -->
		<p v-if="waiting" class="rb-shuffle-run-state tone-warning" data-test="shuffle-waiting">
			<span class="rb-shuffle-run-pill">
				<Icon :name="WAITING_INPUT_VIEW.icon" :size="12" />
				{{ WAITING_INPUT_VIEW.word }}
			</span>
			<span class="rb-shuffle-run-hint">{{ canCheck ? WAITING_INPUT_HINT : WAITING_INPUT_HINT_NO_CHECK }}</span>
			<!-- Check in Shuffle and Skip sit on the block's recovery card in the Build pane, not here: one click there -->
			<button v-if="recoverable" type="button" class="rb-shuffle-run-go" data-test="shuffle-go-recovery" @click="emit('recover')">
				<Icon name="carbon:arrow-left" :size="12" />
				{{ WAITING_GO_TO_CARD }}
			</button>
		</p>
		<p v-else-if="stopped" class="rb-shuffle-run-state tone-warning" data-test="shuffle-stopped-at-input">
			<span class="rb-shuffle-run-pill">
				<Icon :name="STOPPED_AT_INPUT_VIEW.icon" :size="12" />
				{{ STOPPED_AT_INPUT_VIEW.word }}
			</span>
		</p>
		<div v-if="executionId" class="rb-shuffle-run-exec">
			Execution <code><Breakable :text="executionId" mono /></code>
			<button
				type="button"
				class="rb-shuffle-run-copy"
				title="Copy the execution id"
				aria-label="Copy the execution id"
				data-test="shuffle-copy-execution"
				@click="copy(executionId)"
			>
				<Icon name="carbon:copy" :size="12" />
			</button>
			<span v-if="copiedId === executionId" class="rb-shuffle-run-copied">copied</span>
		</div>
		<!-- SB-3: when CoPilot recorded the run starting (its start record), local time with UTC on hover -->
		<div v-if="started" class="rb-shuffle-run-exec rb-shuffle-run-started" :title="started.utc ?? undefined">
			Started {{ started.text }}
		</div>
		<!-- SBD-8: CoPilot kept only the first part of what Shuffle answered -->
		<p v-if="view.resultTruncated" class="rb-shuffle-run-state tone-warning" data-test="shuffle-result-cut">
			<span class="rb-shuffle-run-pill">
				<Icon name="carbon:warning-alt" :size="12" />
				{{ RESULT_CUT_BY_COPILOT }}
			</span>
			<span class="rb-shuffle-run-hint">{{ RESULT_CUT_BY_COPILOT_HINT }}</span>
		</p>
		<!-- SB-3: settled from Shuffle's own record of the run: who checked, when, what Shuffle said -->
		<div v-if="outcome" class="rb-shuffle-run-settled">
			<span class="rb-shuffle-run-settled-tag">
				<Icon name="carbon:checkmark-outline" :size="12" />
				{{ SETTLED_FROM_RECORD }}
			</span>
			<span class="rb-shuffle-run-settled-by">
				checked by {{ visibleText(outcome.checkedBy) }}<template v-if="outcomeAt">
					at <span class="rb-shuffle-run-time" :title="outcomeAt.utc ?? undefined">{{ outcomeAt.text }}</span></template>
			</span>
			<span class="rb-shuffle-run-status" :class="`tone-${tone(outcome.shuffleStatus)}`">{{ visibleText(outcome.shuffleStatus) }}</span>
		</div>
		<!-- SB-3: a check found Shuffle's record final but only partly done: the block is as it was -->
		<p v-if="checked" class="rb-shuffle-run-checked">
			Checked in Shuffle by {{ visibleText(checked.checkedBy) }}<template v-if="checkedAt">
				at <span class="rb-shuffle-run-time" :title="checkedAt.utc ?? undefined">{{ checkedAt.text }}</span>
			</template>: Shuffle
			said {{ visibleText(checked.shuffleStatus) }}; its record can't settle this block.
		</p>
		<p v-if="abort" class="rb-shuffle-run-abort">
			<Icon name="carbon:close-outline" :size="12" />
			{{ ABORT_REQUESTED_TEXT }}
		</p>
		<!-- SB-16: the steps are listed once: under Step results, with their status and result (a waiting run keeps its list) -->
		<p v-if="stepsBelow" class="rb-shuffle-run-steps-below" data-test="shuffle-steps-below">
			{{ view.steps.length }} {{ view.steps.length === 1 ? "step" : "steps" }}: each one's status and result is under Step results below.
		</p>
		<ol v-else-if="view.steps.length" class="rb-shuffle-run-steps">
			<li v-for="(step, i) in view.steps" :key="i">
				<span class="rb-shuffle-run-step-num">{{ i + 1 }}.</span>
				<span class="rb-shuffle-run-step">{{ visibleText(step.label || `Step ${i + 1}`) }}</span>
				<span v-if="step.status" class="rb-shuffle-run-step-status" :class="`tone-${tone(step.status)}`">{{ visibleText(step.status) }}</span>
				<span v-if="waiting && isWaitingStepStatus(step.status)" class="rb-shuffle-run-step-note" data-test="shuffle-step-waiting">
					<Icon name="carbon:help-filled" :size="11" />
					{{ WAITING_STEP_NOTE }}
				</span>
			</li>
		</ol>
		<p class="rb-shuffle-run-note">What Shuffle answered is untrusted: its result is shown below as sent.</p>
	</section>
</template>

<script setup lang="ts">
// SH2: a Shuffle block's run at a glance, above the block's full result (ResultViewer shows `result` and the rest,
// nothing cut): the run's status, Shuffle's execution id and each step with its status. Every string is what
// Shuffle sent (untrusted): text nodes only, hidden characters marked.
import { computed, onBeforeUnmount, ref } from "vue"
import Icon from "@/components/common/Icon.vue"
import { clockText } from "./blockView"
import Breakable from "./Breakable.vue"
import { writeClipboard } from "./clipboard"
import {
	ABORT_REQUESTED_TEXT,
	RESULT_CUT_BY_COPILOT,
	RESULT_CUT_BY_COPILOT_HINT,
	SETTLED_FROM_RECORD,
	shuffleAbortRequested,
	shuffleCheckedRecord,
	shuffleOutcomeRecord,
	shuffleRunView,
	shuffleStartRecord
} from "./shuffle"
import {
	isShuffleStoppedAtInput,
	isShuffleWaiting,
	isWaitingStepStatus,
	STOPPED_AT_INPUT_VIEW,
	WAITING_GO_TO_CARD,
	WAITING_INPUT_HINT,
	WAITING_INPUT_HINT_NO_CHECK,
	WAITING_INPUT_VIEW,
	WAITING_STEP_NOTE
} from "./shuffleWaiting"
import { visibleText } from "./untrustedText"

// status: the block's own status (SB-15 reads a waiting write or change, `interrupted`, from it; without it the data's
// flag alone decides). canCheck: the server offers this caller Check in Shuffle (`can_check_shuffle`).
// stepResults: SB-16, a workflow block's Step results are shown right below, so the step list here isn't repeated.
// recoverable: RB-28D, false while the open run can no longer be read by this analyst (its recovery card is gone, so
// nothing links to it)
const props = withDefaults(defineProps<{ data: unknown; status?: string; canCheck?: boolean; stepResults?: boolean; recoverable?: boolean }>(), {
	status: undefined,
	canCheck: false,
	stepResults: false,
	recoverable: true
})
// SB-15: "Go to its recovery card": the parent selects the block and shows the Build pane, where Check in Shuffle and
// Skip are
const emit = defineEmits<{ recover: [] }>()

const view = computed(() => shuffleRunView(props.data))
// SB-3: the start record (execution id and when it started; never its org reference), a settle from Shuffle's record,
// a check that found it final but partly done, and CoPilot's request that Shuffle stop the run.
const record = computed(() => shuffleStartRecord(props.data))
const outcome = computed(() => shuffleOutcomeRecord(props.data))
const checked = computed(() => shuffleCheckedRecord(props.data))
const abort = computed(() => shuffleAbortRequested(props.data))
const executionId = computed(() => view.value.executionId ?? record.value?.executionId ?? null)
// SB-15: a write or change parked at a User Input step nobody answered, and a read stopped at one
const waiting = computed(() => isShuffleWaiting(props.status ?? "interrupted", props.data))
const stepsBelow = computed(() => props.stepResults && !waiting.value && view.value.steps.length > 0)
const stopped = computed(() => isShuffleStoppedAtInput(props.status ?? "", props.data))

// The execution id is copied whole (it is how the run is found in Shuffle); "copied" shows for a moment.
const copiedId = ref<string | null>(null)
let copiedTimer: ReturnType<typeof setTimeout> | null = null
async function copy(id: string) {
	if (await writeClipboard(id)) {
		copiedId.value = id
		if (copiedTimer) clearTimeout(copiedTimer)
		copiedTimer = setTimeout(() => (copiedId.value = null), 1500)
	}
}
onBeforeUnmount(() => {
	if (copiedTimer) clearTimeout(copiedTimer)
})

/** A recorded time as local text (with its UTC form), or the raw value as visible text when it doesn't parse. */
function timeText(iso: string | null | undefined): { text: string; utc: string | null } | null {
	if (!iso) return null
	const c = clockText(iso)
	return c ? { text: c.local, utc: c.utc } : { text: visibleText(iso), utc: null }
}
const started = computed(() => timeText(record.value?.startedAt))
const outcomeAt = computed(() => timeText(outcome.value?.checkedAt))
const checkedAt = computed(() => timeText(checked.value?.checkedAt))

/** A status word's tone: Shuffle's own words (SUCCESS, FAILURE, ABORTED…), read case-insensitively. */
function tone(status: string): "success" | "error" | "warning" | "muted" {
	const s = status.toLowerCase()
	if (s === "success" || s === "finished" || s === "ok" || s === "completed") return "success"
	if (s.includes("fail") || s.includes("error") || s.includes("abort")) return "error"
	if (s === "executing" || s === "running" || s === "waiting" || s === "skipped") return "warning"
	return "muted"
}
</script>

<style scoped lang="scss">
.rb-shuffle-run {
	padding: 9px 11px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
	background: var(--rb-raise);
	min-width: 0;
	color: var(--rb-fg);
	font-size: 12px;
}
.rb-shuffle-run-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	min-width: 0;
}
.rb-shuffle-run-title {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-weight: 700;
}
.rb-shuffle-run-status,
.rb-shuffle-run-step-status {
	padding: 0 7px;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	&.tone-success { color: var(--rb-ink-success); }
	&.tone-error { color: var(--rb-ink-error); }
	&.tone-warning { color: var(--rb-ink-warning); }
}
.rb-shuffle-run-exec {
	margin-top: 6px;
	min-width: 0;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	code { font-family: var(--rb-mono); color: var(--rb-fg); }
}
.rb-shuffle-run-steps {
	margin: 6px 0 0;
	padding-left: 0;
	list-style: none;
	li {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px 8px;
		min-width: 0;
		margin-bottom: 3px;
		overflow-wrap: anywhere;
	}
}
.rb-shuffle-run-step { min-width: 0; overflow-wrap: anywhere; }
/* the number is drawn (a flex li has no list marker): which step failed reads in order */
.rb-shuffle-run-step-num {
	min-width: 1.6em;
	font-variant-numeric: tabular-nums;
	color: var(--rb-fg-2);
}
.rb-shuffle-run-settled {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	margin-top: 6px;
	min-width: 0;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-shuffle-run-settled-tag {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 0 7px;
	border-radius: var(--rb-rs);
	background: color-mix(in srgb, var(--primary-color) 12%, transparent);
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg);
}
.rb-shuffle-run-settled-by { min-width: 0; overflow-wrap: anywhere; }
.rb-shuffle-run-checked,
.rb-shuffle-run-abort {
	margin: 6px 0 0;
	min-width: 0;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-shuffle-run-abort {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	color: var(--rb-ink-warning);
}
/* SB-15: the waiting (or stopped) state: a pill with its icon and word, then what to do */
.rb-shuffle-run-state {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	margin: 6px 0 0;
	min-width: 0;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg);
	overflow-wrap: anywhere;
}
.rb-shuffle-run-pill {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 0 7px;
	border-radius: var(--rb-rs);
	background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	font-size: 11px;
	font-weight: 700;
	color: var(--rb-ink-warning);
}
.rb-shuffle-run-hint { min-width: 0; overflow-wrap: anywhere; }
.rb-shuffle-run-go {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 1px 7px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	color: var(--rb-fg);
	font-size: 11px;
	font-weight: 600;
	cursor: pointer;
	&:hover { color: var(--primary-color); border-color: var(--primary-color); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
}
.rb-shuffle-run-step-note {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-ink-warning);
}
.rb-shuffle-run-copy {
	display: inline-flex;
	align-items: center;
	margin-left: 4px;
	padding: 1px 3px;
	border: 0;
	border-radius: 4px;
	background: transparent;
	color: var(--rb-fg-2);
	vertical-align: middle;
	cursor: pointer;
	&:hover { color: var(--rb-fg); background: var(--rb-fill); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
}
.rb-shuffle-run-copied {
	margin-left: 4px;
	font-size: 11px;
	color: var(--rb-ink-success);
}
.rb-shuffle-run-steps-below {
	margin: 6px 0 0;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-shuffle-run-note {
	margin: 6px 0 0;
	font-size: 11px;
	color: var(--rb-fg-2);
}
</style>
