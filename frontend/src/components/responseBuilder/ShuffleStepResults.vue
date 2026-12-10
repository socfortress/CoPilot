<template>
	<section v-if="view && (view.steps.length || view.truncated)" class="rb-ssr" :aria-label="STEP_RESULTS_TITLE" data-test="shuffle-step-results">
		<div class="rb-ssr-head">
			<span class="rb-ssr-title">
				<Icon name="carbon:flow" :size="13" />
				{{ STEP_RESULTS_TITLE }}
			</span>
			<span class="rb-ssr-count">{{ view.steps.length }} {{ view.steps.length === 1 ? "step" : "steps" }}</span>
		</div>

		<p v-if="view.truncated" class="rb-ssr-note rb-ssr-warn" data-test="step-results-truncated">
			<Icon name="carbon:warning-alt" :size="12" />
			<span>{{ bannerText }}</span>
		</p>

		<ol v-if="view.steps.length" class="rb-ssr-steps">
			<li v-for="step in view.steps" :key="step.key" class="rb-ssr-step" data-test="step-result" :data-key="step.key">
				<div class="rb-ssr-step-head">
					<span class="rb-ssr-pos">Step {{ step.index === null ? "?" : step.index + 1 }}</span>
					<span class="rb-ssr-label"><bdi>{{ visibleText(step.label || step.key) }}</bdi></span>
					<span class="rb-ssr-status" :class="`tone-${statusOf(step.status).tone}`" data-test="step-status">
						<Icon :name="statusOf(step.status).icon" :size="11" />
						<span>{{ visibleText(statusOf(step.status).word) }}</span>
					</span>
				</div>
				<div v-if="stepResultSubline(step)" class="rb-ssr-sub">{{ visibleText(stepResultSubline(step)) }}</div>
				<div class="rb-ssr-path">
					<code data-test="step-path"><Breakable :text="pathOf(step.key)" mono /></code>
				</div>
				<p v-if="step.resultTruncated" class="rb-ssr-flag" data-test="step-flag">{{ STEP_RESULT_CUT }}</p>
				<p v-if="step.resultOmitted" class="rb-ssr-flag" data-test="step-flag">{{ STEP_RESULT_OMITTED }}</p>
				<p v-if="step.duplicateLabel" class="rb-ssr-flag" data-test="step-flag">{{ STEP_DUPLICATE_LABEL }}</p>
				<p v-if="step.unmatched" class="rb-ssr-flag" data-test="step-flag">{{ STEP_UNMATCHED }}</p>
				<p v-if="step.repeated" class="rb-ssr-flag" data-test="step-flag">{{ STEP_REPEATED }}</p>
				<!-- rb-cap: a long result scrolls inside its box, never cut -->
				<div v-if="step.result && Object.keys(step.result).length" class="rb-ssr-result">
					<JsonTree variant="inline" :data="step.result" :label :base-path="[...basePath, 'step_results', step.key, 'result']" :initial-depth="1" />
				</div>
				<p v-else-if="!step.resultOmitted" class="rb-ssr-empty" data-test="step-no-result">{{ STEP_NO_RESULT }}</p>
			</li>
		</ol>
		<p class="rb-ssr-foot">What Shuffle answered is untrusted.</p>
	</section>
</template>

<script setup lang="ts">
// SB-16: a Shuffle workflow block's own result of each step (backend domain/shuffle.py step_results), in the run's
// order (by `index`, never by the object's key order): the step's label, its app and action, a status pill (icon and
// word), the datapath that binds its result, its flags as fixed notes, and the result in JsonTree (whose "Copy
// datapath" names the real path under `basePath`). Shown for a workflow block's ok data and inside each for-each runs
// row. Every value is untrusted: text nodes only (mustache, Breakable, JsonTree), hidden characters marked, nothing cut.
import type { PathPart } from "./resultShape"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"
import JsonTree from "./JsonTree.vue"
import {
	ROW_STEPS_NOTE,
	STEP_DUPLICATE_LABEL,
	STEP_NO_RESULT,
	STEP_REPEATED,
	STEP_RESULT_CUT,
	STEP_RESULT_OMITTED,
	STEP_RESULTS_CUT_BANNER,
	STEP_RESULTS_TITLE,
	STEP_UNMATCHED,
	stepResultSubline,
	stepResultsView,
	stepStatusView
} from "./shuffleStepResults"
import { visibleText } from "./untrustedText"

// label: the block's name (JsonTree's Copy datapath); basePath: where `data` sits in the block's output (a runs row:
// ['runs', n]); rowIndex: the runs row's index, which names where the item's whole output is
const props = withDefaults(defineProps<{ data: unknown; label?: string; basePath?: PathPart[]; rowIndex?: number | null }>(), {
	label: "",
	basePath: () => [],
	rowIndex: null
})

const view = computed(() => stepResultsView(props.data))
const bannerText = computed(() =>
	props.rowIndex === null ? STEP_RESULTS_CUT_BANNER : `${STEP_RESULTS_CUT_BANNER}. ${ROW_STEPS_NOTE}; the item's whole step results are in items.${props.rowIndex}`
)
const statusOf = stepStatusView
// the datapath that binds a step's result in this block's output (under a runs row: runs.<n>.step_results.<key>.result)
function pathOf(key: string): string {
	return [...props.basePath, "step_results", key, "result"].map(String).join(".")
}
</script>

<style scoped lang="scss">
.rb-ssr {
	margin-bottom: 12px;
	padding: 9px 11px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	background: var(--rb-sunken);
	min-width: 0;
	color: var(--rb-fg);
	font-size: 12px;
}
.rb-ssr-head,
.rb-ssr-step-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	min-width: 0;
}
.rb-ssr-title {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-weight: 700;
}
.rb-ssr-count {
	font-size: 11.5px;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-ssr-note {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	margin: 6px 0 0;
	min-width: 0;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-ssr-warn {
	color: var(--rb-ink-warning);
}
.rb-ssr-steps {
	margin: 6px 0 0;
	padding-left: 0;
	list-style: none;
}
.rb-ssr-step {
	padding: 6px 0;
	min-width: 0;
	border-top: 1px solid var(--rb-line);
	&:first-child {
		border-top: 0;
	}
}
.rb-ssr-pos {
	font-weight: 600;
	font-variant-numeric: tabular-nums;
	color: var(--rb-fg-2);
}
.rb-ssr-label {
	min-width: 0;
	font-weight: 600;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.rb-ssr-status {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	padding: 0 7px;
	border-radius: 999px;
	background: var(--rb-surface);
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	&.tone-success {
		color: var(--rb-ink-success);
	}
	&.tone-error {
		color: var(--rb-ink-error);
	}
	&.tone-warning {
		color: var(--rb-ink-warning);
	}
}
.rb-ssr-sub,
.rb-ssr-path,
.rb-ssr-flag,
.rb-ssr-empty {
	margin: 4px 0 0;
	min-width: 0;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-ssr-path code {
	font-family: var(--rb-mono);
	color: var(--rb-fg);
}
.rb-ssr-flag {
	color: var(--rb-ink-warning);
}
.rb-ssr-result {
	margin-top: 4px;
	min-width: 0;
	max-height: 360px; /* rb-cap: the result scrolls inside its box */
	overflow: auto;
	overflow-wrap: anywhere;
}
.rb-ssr-foot {
	margin: 6px 0 0;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
</style>
