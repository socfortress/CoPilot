<template>
	<section v-if="view" class="rb-srr" aria-label="Recent Shuffle runs">
		<div class="rb-srr-head">
			<span class="rb-srr-title">
				<Icon name="carbon:recently-viewed" :size="13" />
				<span>{{ visibleText(view.header) }}</span>
			</span>
			<span v-if="view.more" class="rb-srr-tag" :title="MORE_HINT">{{ MORE_TAG }}</span>
			<span v-if="view.listingCut" class="rb-srr-tag tone-warning" :title="LISTING_CUT_HINT">{{ LISTING_CUT_TAG }}</span>
			<span v-if="view.dropped > 0" class="rb-srr-tag" :title="DROPPED_HINT">{{ droppedTag(view.dropped) }}</span>
		</div>

		<p v-if="!view.rows.length" class="rb-srr-empty">{{ RUNS_EMPTY_TEXT }}</p>

		<ol v-else class="rb-srr-rows">
			<li v-for="row in view.rows" :key="row.index" class="rb-srr-row" :title="`runs.${row.index}`">
				<div class="rb-srr-row-head">
					<span class="rb-srr-pos">Run {{ row.position }}</span>
					<span class="rb-srr-pill" :class="`tone-${row.pill.tone}`" :title="visibleText(row.pill.raw)">
						<Icon :name="row.pill.icon" :size="12" />
						<span>{{ visibleText(row.pill.word) }}</span>
					</span>
					<span v-if="row.appRefused" class="rb-srr-tag tone-warning" :title="APP_REFUSED_HINT">
						<Icon name="carbon:warning-alt" :size="12" />
						{{ APP_REFUSED_TEXT }}
					</span>
				</div>

				<div class="rb-srr-times">
					<span v-if="row.started">
						Started
						<time :datetime="row.started.utc" :title="`UTC ${row.started.utc}`">{{ row.started.local }}</time>
					</span>
					<span v-if="row.completed">
						Completed
						<time :datetime="row.completed.utc" :title="`UTC ${row.completed.utc}`">{{ row.completed.local }}</time>
					</span>
					<span v-if="row.duration">Took {{ row.duration }}</span>
				</div>

				<div v-if="row.executionId" class="rb-srr-exec">
					Execution <code><Breakable :text="row.executionId" mono /></code>
					<button
						type="button"
						class="rb-srr-btn"
						:title="`Copy the execution id of run ${row.position}`"
						:aria-label="`Copy the execution id of run ${row.position}`"
						@click="copy(row.executionId)"
					>
						<Icon name="carbon:copy" :size="12" />
					</button>
					<span v-if="copiedId === row.executionId" class="rb-srr-copied">copied</span>
				</div>

				<!-- the run's steps (at most 25), collapsed until asked for -->
				<div class="rb-srr-steps">
					<template v-if="row.stepsListed">
						<button
							type="button"
							class="rb-srr-btn rb-srr-toggle"
							:aria-expanded="isOpen(row.index)"
							@click="toggle(row.index)"
						>
							<Icon :name="isOpen(row.index) ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="12" />
							Steps ({{ row.stepCount.toLocaleString() }})
						</button>
						<template v-if="isOpen(row.index)">
							<ol v-if="row.steps.length" class="rb-srr-step-list">
								<li v-for="(s, i) in row.steps" :key="i" class="rb-srr-step">
									<span class="rb-srr-step-label"><Breakable :text="s.label || 'Unnamed step'" /></span>
									<span v-if="s.app || s.action" class="rb-srr-step-what">
										<Breakable :text="[s.app, s.action].filter(Boolean).join(' · ')" mono />
									</span>
									<span class="rb-srr-pill" :class="`tone-${s.pill.tone}`" :title="visibleText(s.pill.raw)">
										<Icon :name="s.pill.icon" :size="12" />
										<span>{{ visibleText(s.pill.word) }}</span>
									</span>
								</li>
							</ol>
							<p v-if="row.stepsTruncated" class="rb-srr-sub">{{ stepsMoreText(row.stepCount) }}</p>
						</template>
					</template>
					<p v-else class="rb-srr-sub">{{ STEPS_UNLISTED_TEXT }}</p>
				</div>

				<template v-if="row.result">
					<!-- Copy datapath names the block's real path: <block>:runs.<index>.result.<key> -->
					<div class="rb-srr-result">
						<JsonTree variant="inline" :data="row.result" :label :base-path="['runs', row.index, 'result']" :initial-depth="1" />
					</div>
				</template>
				<span v-if="row.resultTruncated" class="rb-srr-tag tone-warning" :title="RESULT_CUT_HINT">{{ RESULT_CUT_TAG }}</span>
			</li>
		</ol>

		<p class="rb-srr-foot">What Shuffle answered is untrusted.</p>
	</section>
</template>

<script setup lang="ts">
// SB-6: "Recent runs of a Shuffle workflow": the runs Shuffle recorded, newest first. A header naming the workflow
// with the server's flags (more runs in Shuffle, the listing cut, entries left out), then per run its status (icon and
// word), times (local, UTC in the title), duration, execution id (copyable), whether an app refused inside a success,
// its steps on request and its result. A failed block renders nothing here: ResultViewer shows the server's error.
// Every value is Shuffle's (untrusted): text nodes only (mustache, Breakable, JsonTree), hidden characters marked,
// nothing cut or clamped.
import { computed, ref, shallowRef } from "vue"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"
import { writeClipboard } from "./clipboard"
import JsonTree from "./JsonTree.vue"
import {
	APP_REFUSED_HINT,
	APP_REFUSED_TEXT,
	DROPPED_HINT,
	droppedTag,
	LISTING_CUT_HINT,
	LISTING_CUT_TAG,
	MORE_HINT,
	MORE_TAG,
	RESULT_CUT_HINT,
	RESULT_CUT_TAG,
	RUNS_EMPTY_TEXT,
	shuffleRecentRunsView,
	STEPS_UNLISTED_TEXT,
	stepsMoreText
} from "./shuffleRuns"
import { visibleText } from "./untrustedText"

// label: the block's name, so a run result's "Copy datapath" names the block (as ResultViewer's tree does)
const props = withDefaults(defineProps<{ data: unknown; label?: string }>(), { label: "" })

const view = computed(() => shuffleRecentRunsView(props.data))
const open = shallowRef<ReadonlySet<number>>(new Set())
const copiedId = ref<string | null>(null)

function isOpen(index: number): boolean {
	return open.value.has(index)
}
function toggle(index: number) {
	const next = new Set(open.value)
	if (next.has(index)) next.delete(index)
	else next.add(index)
	open.value = next
}

async function copy(id: string) {
	if (!(await writeClipboard(id))) return
	copiedId.value = id
	setTimeout(() => {
		if (copiedId.value === id) copiedId.value = null
	}, 1500)
}
</script>

<style scoped lang="scss">
.rb-srr {
	margin-bottom: 12px;
	padding: 9px 11px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	background: var(--rb-sunken);
	min-width: 0;
	color: var(--rb-fg);
	font-size: 12px;
	overflow-wrap: anywhere;
}
.rb-srr-head,
.rb-srr-row-head,
.rb-srr-times,
.rb-srr-exec,
.rb-srr-step {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	min-width: 0;
}
.rb-srr-title {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	font-weight: 700;
	overflow-wrap: anywhere;
}
.rb-srr-tag,
.rb-srr-pill {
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
	&.tone-success { color: var(--rb-ink-success); }
	&.tone-error { color: var(--rb-ink-error); }
	&.tone-warning { color: var(--rb-ink-warning); }
	&.tone-neutral { color: var(--rb-fg-2); }
}
.rb-srr-empty {
	margin: 6px 0 0;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-srr-rows,
.rb-srr-step-list {
	margin: 6px 0 0;
	padding-left: 0;
	list-style: none;
}
.rb-srr-row {
	padding: 7px 0;
	min-width: 0;
	border-top: 1px solid var(--rb-line);
	&:first-child { border-top: 0; }
}
.rb-srr-pos {
	font-weight: 600;
	font-variant-numeric: tabular-nums;
}
.rb-srr-times,
.rb-srr-exec {
	margin-top: 4px;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	time,
	code { font-family: var(--rb-mono); color: var(--rb-fg); min-width: 0; }
}
.rb-srr-btn {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 1px 4px;
	border: 0;
	border-radius: 4px;
	background: transparent;
	color: var(--rb-fg-2);
	font: inherit;
	cursor: pointer;
	&:hover { background: var(--rb-surface); color: var(--rb-fg); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
}
.rb-srr-toggle {
	font-size: 11.5px;
	font-weight: 600;
}
.rb-srr-copied { font-size: 11px; color: var(--rb-ink-success); }
.rb-srr-steps { margin-top: 4px; min-width: 0; }
.rb-srr-step {
	padding: 3px 0 3px 16px;
	font-size: 11.5px;
}
.rb-srr-step-label { min-width: 0; font-weight: 600; }
.rb-srr-step-what { min-width: 0; color: var(--rb-fg-2); }
.rb-srr-sub {
	margin: 4px 0 0;
	min-width: 0;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
/* scrolled, never clipped: every byte the server kept stays reachable */
.rb-srr-result {
	margin: 4px 0;
	min-width: 0;
	max-height: 320px; /* rb-cap: scrolls inside, every byte reachable */
	overflow: auto;
}
.rb-srr-foot {
	margin: 6px 0 0;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
</style>
