<template>
	<section v-if="rows.length" class="rb-inner" aria-label="Inside this sub-playbook">
		<div class="rb-inner-head">
			<span class="rb-inner-title">Inside this sub-playbook</span>
			<span v-if="progressText" class="rb-inner-progress">{{ progressText }}</span>
		</div>
		<p v-if="exitCount" class="rb-inner-note">
			{{ exitCount === 1 ? "Includes 1 join CoPilot added to merge the sub-playbook's branches" : `Includes ${exitCount} joins CoPilot added to merge the sub-playbook's branches` }}
		</p>

		<!-- the rows that need a decision (or an approved change running) always show, with their card; then the rows
		     that need attention (a failure, a change that did not run), never folded away -->
		<div
			v-for="row in shownRows"
			:key="row.nodeId"
			:ref="el => setRowEl(row.nodeId, el)"
			class="rb-inner-row"
			:class="{ 'has-card': row.hasCard, 'is-focused': row.nodeId === focus }"
			:aria-current="row.nodeId === focus ? 'true' : undefined"
			:data-node-id="row.nodeId"
		>
			<div class="rb-inner-line">
				<span class="rb-inner-status" :class="`tone-${statusOf(row).tone}`">
					<Icon :name="statusOf(row).icon" :size="12" />
					{{ statusOf(row).word }}
				</span>
				<span class="rb-inner-label"><Breakable :text="row.label" mono /></span>
				<span v-if="showType(row)" class="rb-inner-type"><Breakable :text="row.typeLabel" /></span>
				<span v-if="row.identifier" class="rb-inner-ident"><Breakable :text="row.identifier" mono /></span>
				<span v-if="row.path" class="rb-inner-path">in: <Breakable :text="row.path" /></span>
				<span v-if="attemptOf(row)" class="rb-inner-attempt">{{ attemptOf(row) }}</span>
			</div>
			<NodeCards
				v-if="cardShown(row)"
				:node-id="row.nodeId"
				:result="row.run"
				:risk="row.risk"
				:untrusted="row.untrusted"
				:prompt="row.prompt"
				:label="row.label"
			/>
			<!-- an error with its check card still says what failed (the card only says how to check it) -->
			<div v-if="(!cardShown(row) || row.run.status === 'error') && detailOf(row)" class="rb-inner-detail" :class="{ 'is-error': row.run.status === 'error' }">{{ visibleText(detailOf(row)) }}</div>
		</div>

		<!-- the rest, behind a disclosure (open by default for a short list) -->
		<template v-if="otherRows.length">
			<button type="button" class="rb-inner-toggle" :aria-expanded="othersOpen ? 'true' : 'false'" @click="toggleOthers">
				<Icon :name="othersOpen ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="12" />
				{{ othersOpen ? `Hide the ${otherRows.length} other inner ${otherRows.length === 1 ? "block" : "blocks"}` : `Show the ${otherRows.length} other inner ${otherRows.length === 1 ? "block" : "blocks"}` }}
			</button>
			<template v-if="othersOpen">
				<div
					v-for="row in otherRows"
					:key="row.nodeId"
					:ref="el => setRowEl(row.nodeId, el)"
					class="rb-inner-row"
					:class="{ 'is-focused': row.nodeId === focus }"
					:aria-current="row.nodeId === focus ? 'true' : undefined"
					:data-node-id="row.nodeId"
				>
					<div class="rb-inner-line">
						<span class="rb-inner-status" :class="`tone-${statusOf(row).tone}`">
							<Icon :name="statusOf(row).icon" :size="12" />
							{{ statusOf(row).word }}
						</span>
						<span class="rb-inner-label"><Breakable :text="row.label" mono /></span>
						<span v-if="showType(row)" class="rb-inner-type"><Breakable :text="row.typeLabel" /></span>
						<span v-if="row.identifier" class="rb-inner-ident"><Breakable :text="row.identifier" mono /></span>
						<span v-if="row.path" class="rb-inner-path">in: <Breakable :text="row.path" /></span>
						<span v-if="attemptOf(row)" class="rb-inner-attempt">{{ attemptOf(row) }}</span>
					</div>
					<div v-if="detailOf(row)" class="rb-inner-detail" :class="{ 'is-error': row.run.status === 'error' }">{{ visibleText(detailOf(row)) }}</div>
				</div>
			</template>
		</template>
	</section>
</template>

<script setup lang="ts">
import type { ComponentPublicInstance } from "vue"
// A sub-playbook block's inner blocks (D24). The backend inlines a sub-playbook at launch (`<block>/<inner id>`),
// so the block's own card is only a rollup; here its inspector lists every inner block, with the same approval and
// prompt cards a top-level block shows (NodeCards), so an inner decision is taken from the block itself. Every
// value (names, questions, summaries, errors) is untrusted text: mustache, Breakable or visibleText, never markup.
import type { InnerRow } from "./subplaybookRuns"
import { computed, nextTick, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { attemptText, statusView } from "./blockView"
import Breakable from "./Breakable.vue"
import { decisionReasonOf, REASON_LABEL } from "./decisionReason"
import NodeCards from "./NodeCards.vue"
import { innerProgressText } from "./subplaybookRuns"
import { visibleText } from "./untrustedText"

const props = defineProps<{ blockId: string }>()

/** Past this many rows without a card, the rest start folded (the same pattern as "Show optional parameters"). */
const OPEN_UP_TO = 8

const ctx = useBuilderContext()

const rows = computed<InnerRow[]>(() => ctx.subplaybookInner?.(props.blockId) ?? [])
// Always shown: a decision card, or something that went wrong. The rest sits behind the disclosure.
const shownRows = computed(() => rows.value.filter(r => r.hasCard || r.attention))
const otherRows = computed(() => rows.value.filter(r => !r.hasCard && !r.attention))
const focus = computed(() => ctx.innerFocusId?.value ?? null)
// RB-28D: the open run can no longer be read by this analyst: no inner decision card (the block's pane says why)
const runGone = computed(() => !!ctx.runUnavailableNotice?.value)
function cardShown(row: InnerRow): boolean {
	return row.hasCard && !runGone.value
}
const rollup = computed(() => ctx.nodes?.value?.find(n => n.id === props.blockId)?.data.result?.inner_rollup ?? null)
const progressText = computed(() => (rollup.value ? innerProgressText(rollup.value) : ""))
// The synthetic exit joins count toward `k/n inner` but are never listed: say so, so the count can be read.
const exitCount = computed(() => (rollup.value ? Math.max(0, rollup.value.total - rows.value.length) : 0))

// The analyst's own choice to show or hide the other rows; until they choose, a short list is open, a long one folded.
const othersChoice = ref<boolean | null>(null)
const othersOpen = computed(() => othersChoice.value ?? otherRows.value.length <= OPEN_UP_TO)
function toggleOthers() {
	othersChoice.value = !othersOpen.value
}
// A different block selected starts from its own default.
watch(
	() => props.blockId,
	() => {
		othersChoice.value = null
	}
)

// A skip only deferred behind an open block reads as waiting, the way `k/n inner` counts it (never "Skipped").
function statusOf(row: InnerRow) {
	if (row.deferred) return { ...statusView("pending"), word: "Waiting" }
	return statusView(row.run.status, row.run.data, { nodeType: row.run.node_type })
}
// D34: "Re-run attempt N" once an interrupted inner block was run again (R18 `attempt`).
function attemptOf(row: InnerRow): string {
	return attemptText(row.run.attempt)
}
// The type always shows beside a name, so a free-text name never hides what kind of block it is.
function showType(row: InnerRow): boolean {
	return row.typeLabel !== row.label
}
function detailOf(row: InnerRow): string {
	if (row.deferred) return "Runs once the open block before it settles, if its branch is taken"
	// RB-10D: a denied or withdrawn inner block's reason, the decider's own words (as text)
	const reason = decisionReasonOf(row.run)
	if (reason) return `${row.run.summary || ""}${row.run.summary ? " · " : ""}${REASON_LABEL}: ${reason}`
	return (row.run.status === "error" ? row.run.error || row.run.summary : row.run.summary) || ""
}

const rowEls = new Map<string, Element>()
function setRowEl(id: string, el: Element | ComponentPublicInstance | null) {
	if (el instanceof Element) rowEls.set(id, el)
	else rowEls.delete(id)
}

// A focused row (a Debugger or timeline click on an inner block) is opened, marked and scrolled into view.
watch(
	focus,
	async id => {
		if (!id) return
		if (otherRows.value.some(r => r.nodeId === id)) othersChoice.value = true
		await nextTick()
		rowEls.get(id)?.scrollIntoView?.({ block: "nearest" })
	},
	{ immediate: true }
)
</script>

<style scoped lang="scss">
// a block inside a block: a quiet frame on the pane (or the step) it sits in, its rows parted by hairlines
.rb-inner {
	display: flex;
	flex-direction: column;
	min-width: 0;
	margin: 0;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
	background: var(--rb-fill);
}
.rb-inner-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 6px;
	padding: 8px 10px;
	.rb-inner-title {
		font-size: 11px;
		font-weight: 600;
		line-height: 1.3;
		letter-spacing: 0.01em;
		color: var(--rb-fg-2);
	}
	.rb-inner-progress {
		font-family: var(--rb-mono);
		font-size: 11px;
		color: var(--rb-fg-3);
	}
}
.rb-inner-note {
	margin: 0;
	padding: 0 10px 8px;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-inner-row {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
	padding: 8px 10px;
	border-top: 1px solid var(--rb-hair);
	&.is-focused {
		outline: 2px solid var(--primary-color);
		outline-offset: -2px;
		border-radius: var(--rb-rs);
	}
}
.rb-inner-line {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 6px;
	min-width: 0;
}
.rb-inner-status {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-height: 20px;
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	font-size: 11px;
	font-weight: 500;
	line-height: 1.3;
	color: var(--rb-fg-2);
	&.tone-success {
		color: var(--rb-ink-success);
		background: color-mix(in srgb, var(--success-color) 14%, transparent);
	}
	&.tone-error {
		color: var(--rb-ink-error);
		background: color-mix(in srgb, var(--error-color) 16%, transparent);
	}
	&.tone-warning {
		color: var(--rb-ink-warning);
		background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	}
	&.tone-info {
		color: var(--rb-ink-info);
		background: color-mix(in srgb, var(--info-color) 20%, transparent);
	}
}
.rb-inner-label {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12px;
	font-weight: 600;
	color: var(--rb-fg);
}
.rb-inner-type {
	min-height: 20px;
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	font-size: 11px;
	font-weight: 500;
	line-height: 1.5;
	color: var(--rb-fg);
	overflow-wrap: anywhere;
}
.rb-inner-ident {
	min-width: 0;
	font-size: 11px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-inner-path {
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	font-size: 11px;
	line-height: 1.5;
	color: var(--rb-fg-2);
	background: var(--rb-fill);
	overflow-wrap: anywhere;
}
.rb-inner-attempt {
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	font-size: 11px;
	font-weight: 500;
	line-height: 1.5;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	overflow-wrap: anywhere;
}
.rb-inner-detail {
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	&.is-error {
		color: var(--rb-ink-error);
	}
}
.rb-inner-toggle {
	align-self: flex-start;
	display: inline-flex;
	align-items: center;
	gap: 4px;
	margin: 0;
	padding: 8px 10px;
	border: none;
	border-top: 1px solid var(--rb-hair);
	width: 100%;
	background: transparent;
	cursor: pointer;
	font: 500 12px/1.3 var(--font-family);
	text-align: left;
	color: var(--rb-ink-primary);
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -2px;
		border-radius: var(--rb-rs);
	}
}
</style>
