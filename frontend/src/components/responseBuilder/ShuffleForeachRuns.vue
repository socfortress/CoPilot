<template>
	<section v-if="view" class="rb-sfe" :aria-label="title" :data-test="datastore ? 'sfe-datastore' : 'sfe-shuffle'">
		<div class="rb-sfe-head">
			<span class="rb-sfe-title">
				<Icon name="carbon:repeat" :size="13" />
				{{ title }}
			</span>
			<span v-if="counts" class="rb-sfe-counts">{{ counts }}</span>
		</div>

		<!-- the list was longer than the block runs over (10 for a Shuffle read, 25 for a datastore block): the server's own note says so -->
		<p v-if="view.itemCap" class="rb-sfe-note">
			<Icon name="carbon:information" :size="12" />
			<span>The list held {{ view.itemCap.total }} items; {{ visibleText(view.itemCap.note) }}</span>
		</p>
		<p v-if="view.allRunCapped && !datastore" class="rb-sfe-note rb-sfe-warn">
			<Icon name="carbon:warning-alt" :size="12" />
			<span>{{ RUN_CAP_RELAUNCH }}</span>
		</p>

		<ol v-if="view.rows.length" class="rb-sfe-rows">
			<li v-for="row in view.rows" :key="row.index" class="rb-sfe-row" :title="`runs.${row.index}`">
				<div class="rb-sfe-row-head">
					<span class="rb-sfe-pos">Item {{ row.position }}</span>
					<span class="rb-sfe-status" :class="`tone-${row.tone}`">{{ row.statusWord }}</span>
					<span v-if="row.itemTruncated" class="rb-sfe-tag" :title="SHORTENED_HINT">{{ SHORTENED_TAG }}</span>
				</div>
				<div class="rb-sfe-item">{{ visibleText(row.item) }}</div>
				<p v-if="row.itemTruncated" class="rb-sfe-sub">{{ SHORTENED_HINT }}</p>
				<p v-if="row.error" class="rb-sfe-error" :class="`tone-${row.tone}`">{{ visibleText(row.error) }}</p>
				<div v-if="row.result" class="rb-sfe-result">
					<!-- Copy datapath names the block's real path: <block>:runs.<index>.result.<key> -->
					<JsonTree variant="inline" :data="row.result" :label :base-path="['runs', row.index, 'result']" :initial-depth="1" :datastore-entries="datastore" />
				</div>
				<p v-if="row.resultTruncated" class="rb-sfe-sub">
					CoPilot kept the first 16 KB of this result; the whole output is in items.{{ row.index }}
				</p>
				<!-- SB-16: a workflow item's own result of each step (Copy datapath names runs.<index>.step_results...) -->
				<ShuffleStepResults v-if="!datastore && row.stepData" :data="row.stepData" :label :base-path="['runs', row.index]" :row-index="row.index" />
				<!-- SB-16: the row's copy was cut: the item's whole step results (items.<index>, up to 64 KB), on request -->
				<template v-if="!datastore && row.itemStepData">
					<button
						type="button"
						class="rb-sfe-toggle"
						:aria-expanded="openItemSteps.has(row.index)"
						data-test="sfe-item-steps-toggle"
						@click="toggleItemSteps(row.index)"
					>
						<Icon :name="openItemSteps.has(row.index) ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="12" />
						Full step results (items.{{ row.index }})
					</button>
					<ShuffleStepResults v-if="openItemSteps.has(row.index)" :data="row.itemStepData" :label :base-path="['items', row.index]" />
				</template>
				<div v-if="row.executionId" class="rb-sfe-exec">
					Execution <code><Breakable :text="row.executionId" mono /></code>
					<button
						type="button"
						class="rb-sfe-copy"
						:title="`Copy the execution id of item ${row.position}`"
						:aria-label="`Copy the execution id of item ${row.position}`"
						@click="copy(row.executionId)"
					>
						<Icon name="carbon:copy" :size="12" />
					</button>
					<span v-if="copiedId === row.executionId" class="rb-sfe-copied">copied</span>
				</div>
			</li>
		</ol>
		<!-- no rows (an interrupted block): the items' runs as they started, so they can be found in Shuffle -->
		<div v-else-if="view.started.length" class="rb-sfe-started">
			<div class="rb-sfe-sub-title">Started in Shuffle</div>
			<ul class="rb-sfe-list">
				<li v-for="s in view.started" :key="s.item">
					Item {{ s.item + 1 }} · execution <code><Breakable :text="s.executionId" mono /></code>
					<button
						type="button"
						class="rb-sfe-copy"
						:title="`Copy the execution id of item ${s.item + 1}`"
						:aria-label="`Copy the execution id of item ${s.item + 1}`"
						@click="copy(s.executionId)"
					>
						<Icon name="carbon:copy" :size="12" />
					</button>
					<span v-if="copiedId === s.executionId" class="rb-sfe-copied">copied</span>
				</li>
			</ul>
		</div>

		<!-- earlier attempts (a restart cut one and it was run again): plain records, never checked in Shuffle -->
		<div v-if="view.previous.length" class="rb-sfe-previous">
			<button type="button" class="rb-sfe-toggle" :aria-expanded="previousOpen" @click="previousOpen = !previousOpen">
				<Icon :name="previousOpen ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="12" />
				Earlier attempts ({{ view.previous.length }})
			</button>
			<ul v-if="previousOpen" class="rb-sfe-list">
				<li v-for="(p, i) in view.previous" :key="i">
					{{ attemptLabel(p.attempt) }} · Item {{ p.item + 1 }} · execution <code><Breakable :text="p.executionId" mono /></code>
					<button
						type="button"
						class="rb-sfe-copy"
						:title="`Copy the execution id of ${attemptLabel(p.attempt)}, item ${p.item + 1}`"
						:aria-label="`Copy the execution id of ${attemptLabel(p.attempt)}, item ${p.item + 1}`"
						@click="copy(p.executionId)"
					>
						<Icon name="carbon:copy" :size="12" />
					</button>
					<span v-if="copiedId === p.executionId" class="rb-sfe-copied">copied</span>
				</li>
			</ul>
		</div>

		<!-- SB-9: a datastore loop starts no Shuffle run, so there is nothing to check in Shuffle and no app run to count -->
		<template v-if="datastore">
			<p class="rb-sfe-foot" data-test="sfe-datastore-foot">{{ datastoreFoot }}</p>
		</template>
		<template v-else>
			<p class="rb-sfe-foot">{{ NOT_CHECKABLE_LEAD }}{{ FOREACH_NOT_CHECKABLE }}</p>
			<p class="rb-sfe-foot">What Shuffle answered is untrusted.</p>
		</template>
	</section>
</template>

<script setup lang="ts">
// SB-7: a for-each Shuffle read block's runs, one row per item in list order (backend foreach_item_row): the item text
// as the server sent it (a "shortened" tag when the server cut it, never cut here), the status, the server's error
// verbatim (a "Not sent" row included), an ok item's result and its Shuffle execution id. The server's counts and the
// note of a list it cut, the earlier attempts' runs (collapsed) and why Check in Shuffle isn't offered. Every value is
// untrusted: text nodes only (mustache, Breakable, JsonTree), hidden characters marked.
//
// SB-9: a Shuffle datastore read or write in a for-each (`nodeType`) has the same rows (up to 25), with no Shuffle
// execution (a row has none), no Check-in-Shuffle footer and no app-run cap; a write the run's write budget left unsent
// reads "Not sent" with the server's text.
import { computed, ref } from "vue"
import Icon from "@/components/common/Icon.vue"
import { MAX_WRITES_PER_RUN } from "./actionDoc"
import Breakable from "./Breakable.vue"
import { writeClipboard } from "./clipboard"
import JsonTree from "./JsonTree.vue"
import { SHUFFLE_DATASTORE_TYPE } from "./shuffle"
import {
	attemptLabel,
	FOREACH_NOT_CHECKABLE,
	foreachCountsText,
	isDatastoreForeachType,
	NOT_CHECKABLE_LEAD,
	RUN_CAP_RELAUNCH,
	SHORTENED_HINT,
	SHORTENED_TAG,
	shuffleForeachView
} from "./shuffleForeach"
import ShuffleStepResults from "./ShuffleStepResults.vue"
import { visibleText } from "./untrustedText"

// label: the block's name, so an item result's "Copy datapath" names the block (as ResultViewer's tree does)
// nodeType: the block's type; a datastore read or write shows its own loop (SB-9)
const props = withDefaults(defineProps<{ data: unknown; label?: string; nodeType?: string }>(), { label: "", nodeType: "" })

const datastore = computed(() => isDatastoreForeachType(props.nodeType))
const datastoreWrite = computed(() => props.nodeType === SHUFFLE_DATASTORE_TYPE.write)
const title = computed(() => {
	if (!datastore.value) return "Shuffle runs per item"
	return datastoreWrite.value ? "Datastore writes per item" : "Datastore reads per item"
})
const datastoreFoot = computed(() =>
	datastoreWrite.value
		? `Each item sent was one datastore write, one of the run's ${MAX_WRITES_PER_RUN} writes; no Shuffle app run.`
		: "What the datastore holds is untrusted: Shuffle workflows and people write it."
)
const view = computed(() => shuffleForeachView(props.data, props.nodeType))
const counts = computed(() => (view.value ? foreachCountsText(view.value) : ""))
const previousOpen = ref(false)
// SB-16: the rows whose item's whole step results are open
const openItemSteps = ref(new Set<number>())
function toggleItemSteps(index: number) {
	const next = new Set(openItemSteps.value)
	if (next.has(index)) next.delete(index)
	else next.add(index)
	openItemSteps.value = next
}
const copiedId = ref<string | null>(null)

async function copy(id: string) {
	if (!(await writeClipboard(id))) return
	copiedId.value = id
	setTimeout(() => {
		if (copiedId.value === id) copiedId.value = null
	}, 1500)
}
</script>

<style scoped lang="scss">
/* a row's own Step results card keeps its room among the row's lines */
.rb-sfe :deep(.rb-ssr) { margin: 6px 0 8px; }
.rb-sfe {
	padding: 9px 11px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
	background: var(--rb-raise);
	min-width: 0;
	color: var(--rb-fg);
	font-size: 12px;
}
.rb-sfe-head,
.rb-sfe-row-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	min-width: 0;
}
.rb-sfe-title {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-weight: 700;
}
.rb-sfe-counts {
	font-size: 11.5px;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
	overflow-wrap: anywhere;
}
.rb-sfe-note {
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
.rb-sfe-warn { color: var(--rb-ink-warning); }
.rb-sfe-rows,
.rb-sfe-list {
	margin: 6px 0 0;
	padding-left: 0;
	list-style: none;
}
.rb-sfe-row {
	padding: 6px 0;
	min-width: 0;
	border-top: 1px solid var(--rb-line);
	&:first-child { border-top: 0; }
}
.rb-sfe-pos {
	font-weight: 600;
	font-variant-numeric: tabular-nums;
}
.rb-sfe-status,
.rb-sfe-tag {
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
.rb-sfe-tag { color: var(--rb-ink-warning); }
.rb-sfe-item {
	margin-top: 4px;
	min-width: 0;
	font-family: var(--rb-mono);
	font-size: 11.5px;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.rb-sfe-sub,
.rb-sfe-error {
	margin: 4px 0 0;
	min-width: 0;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-sfe-error {
	color: var(--rb-ink-error);
	/* a "Not sent" or cancelled item was never attempted: its reason reads muted like its pill, not as a failure */
	&.tone-muted { color: var(--rb-fg-2); }
	&.tone-warning { color: var(--rb-ink-warning); }
}
.rb-sfe-result {
	margin-top: 4px;
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-sfe-exec,
.rb-sfe-list li {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px;
	margin-top: 4px;
	min-width: 0;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	code { font-family: var(--rb-mono); color: var(--rb-fg); min-width: 0; }
}
.rb-sfe-copy,
.rb-sfe-toggle {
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
	&:hover { background: var(--rb-fill); color: var(--rb-fg); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
}
.rb-sfe-toggle {
	font-size: 11.5px;
	font-weight: 600;
}
.rb-sfe-copied { font-size: 11px; color: var(--rb-ink-success); }
.rb-sfe-started,
.rb-sfe-previous { margin-top: 6px; min-width: 0; }
.rb-sfe-sub-title {
	font-size: 11.5px;
	font-weight: 600;
	color: var(--rb-fg-2);
}
.rb-sfe-foot {
	margin: 6px 0 0;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
</style>
