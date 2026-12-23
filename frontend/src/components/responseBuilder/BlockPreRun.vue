<template>
	<div class="rb-pre">
		<!-- the block's views before it has run: what it will receive; its result has nothing to show yet -->
		<div class="rbc-tabs rbc-tabs--sm" role="tablist" aria-label="Show for this block">
			<button
				:id="`${uid}-tab-inputs`"
				type="button"
				role="tab"
				class="rbc-tab"
				:aria-selected="shown === 'inputs' ? 'true' : 'false'"
				:aria-controls="`${uid}-panel`"
				data-testid="data-block-tab-inputs"
				@click="emit('update:tab', 'inputs')"
			>
				Inputs
			</button>
			<button
				type="button"
				role="tab"
				class="rbc-tab"
				aria-selected="false"
				disabled
				:title="NO_RESULT_TITLE"
				data-testid="data-block-tab-result"
			>
				Result
			</button>
			<button
				v-if="logTab"
				:id="`${uid}-tab-log`"
				type="button"
				role="tab"
				class="rbc-tab"
				:aria-selected="shown === 'log' ? 'true' : 'false'"
				:aria-controls="`${uid}-panel`"
				data-testid="data-block-tab-log"
				@click="emit('update:tab', 'log')"
			>
				Log
			</button>
		</div>

		<div v-if="shown === 'log'" :id="`${uid}-panel`" class="rb-pre-host" role="tabpanel" :aria-labelledby="`${uid}-tab-log`">
			<slot name="log" />
		</div>

		<template v-else>
			<div :id="`${uid}-panel`" class="rbc-pb rb-pre-body" role="tabpanel" :aria-labelledby="`${uid}-tab-inputs`">
				<p class="rbc-mu rb-pre-lead" data-test="pre-lead">{{ lead }}</p>

				<div class="rbc-fld">
					<span class="rbc-lb">Resolved inputs</span>
					<p v-if="notStored" class="rbc-mu rbc-t12 rb-pre-none" data-test="pre-not-stored">{{ NOT_STORED }}</p>
					<template v-else>
						<!-- a logic block reads as its sentence, as its card does (operands whole, untrusted text) -->
						<div v-if="sentence" class="rb-pre-sentence" data-test="pre-sentence"><BlockSentence :sentence size="panel" /></div>
						<dl v-if="rows.length" class="rb-pre-rows">
							<div v-for="row in rows" :key="row.name" class="rb-pre-row" :data-test="`pre-row-${row.name}`">
								<dt class="rbc-mu rb-pre-k"><Breakable :text="row.label" /></dt>
								<dd class="rb-pre-v">
									<span v-if="row.bad" class="rb-pre-bad">
										<Icon name="carbon:warning-alt" :size="13" />
										<span>{{ visibleText(row.value) }}</span>
									</span>
									<span v-else-if="row.value" class="rbc-mono rbc-t12 rb-pre-val">{{ visibleText(row.value) }}</span>
									<span v-if="row.tag" class="rbc-tag rb-pre-tag" :class="row.tagTone ? `rbc-tag--${row.tagTone}` : ''">{{ visibleText(row.tag) }}</span>
									<!-- a value an earlier block produces exists only once that block has run: said, never invented -->
									<span v-if="row.later" class="rbc-mu3 rbc-t11 rb-pre-later">{{ visibleText(row.later) }}</span>
									<!-- CF-8: an optional binding and what it reads when its block didn't run, whole -->
									<span v-if="row.optional" class="rbc-mu3 rbc-t11 rb-pre-later" data-test="pre-optional">
										if that block doesn't run: <span class="rbc-mono">{{ row.fallback ? visibleText(row.fallback) : "(empty text)" }}</span>
									</span>
									<span v-if="row.warning" class="rb-pre-warn">
										<Icon name="carbon:warning-alt" :size="12" />
										<span>{{ row.warning }}</span>
									</span>
								</dd>
							</div>
						</dl>
						<p v-else-if="!sentence" class="rbc-mu rbc-t12 rb-pre-none" data-test="pre-no-inputs">This block takes no inputs.</p>
						<p v-if="optionalUnset" class="rbc-mu3 rbc-t12 rb-pre-none">
							{{ optionalUnset }} optional input{{ optionalUnset === 1 ? "" : "s" }} not set
						</p>
					</template>
				</div>

				<div v-if="needsApproval" class="rbc-al rbc-al--warn" role="note" data-test="pre-approval">
					<Icon name="carbon:locked" :size="16" class="rbc-al-icon" />
					<div>
						<b>Needs approval.</b>
						The run stops here until someone allowed to approve it does; the change then runs as the approver.
					</div>
				</div>

				<div v-if="conditions.length" class="rbc-fld" data-test="pre-conditions">
					<span class="rbc-lb">{{ conditions.length === 1 ? "Runs only if" : "Hangs on these branches" }}</span>
					<div v-for="c in conditions" :key="c.key" class="rbc-card rb-pre-cond">
						<Icon name="carbon:branch" :size="15" class="rb-pre-cond-i" />
						<div class="rb-pre-cond-t">
							<span>
								“<Breakable :text="c.source" />” {{ c.verb }} <b v-if="c.word">{{ c.word }}</b>
							</span>
							<span v-if="c.sentence" class="rbc-mu rbc-t12"><BlockSentence :sentence="c.sentence" size="row" /></span>
						</div>
					</div>
				</div>

				<!-- RB-24: only a run shows what a block returns -->
				<p class="rb-pre-foot" role="note">
					<Icon name="carbon:information" :size="14" />
					<span>{{ NO_RESULTS_TEXT }}</span>
				</p>
			</div>

			<div class="rbc-pf">
				<span class="rbc-x" />
				<button type="button" class="rbc-btn rbc-btn--ter" data-test="pre-edit" @click="editInBuild">
					<Icon name="carbon:edit" :size="15" />
					Edit this block in Build
				</button>
			</div>
		</template>
	</div>
</template>

<script setup lang="ts">
// A block in Run before it has a result (board A4, "pre_panel"): what it will receive when the run reaches it.
// Each input is read from the block's own bindings as its card reads them (blockView inputRows): a run input shows
// the value the run would start with and whether it came from the alert or was typed; a value typed on the block is
// said so; a value an earlier block produces is named by that block and its path, and said to exist only once that
// block has run (never resolved here). Under them: the approval a change needs, and the branch the block hangs on
// (from its incoming edges). "Edit this block in Build" opens its settings.
import type { BlockSentence as Sentence } from "./blockSentence"
import type { InputRow } from "./blockView"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { computed, useId } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { labelSelectRows, sentenceForNode } from "./blockSentence"
import BlockSentence from "./BlockSentence.vue"
import { categoryOf, inputRows, launchedInputs, NOT_STORED } from "./blockView"
import Breakable from "./Breakable.vue"
import { normalizeBranch } from "./edgeRouting"
import { END_ID, START_ID } from "./graphView"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	node: FlowNode
	/** The view on screen: the inputs, or the block's own log (drawn by the host in the `log` slot). */
	tab: "inputs" | "log"
	/** Whether the Log view is offered (a run is open, so the block may have log lines). */
	logTab?: boolean
}>()
const emit = defineEmits<{ (e: "update:tab", tab: "inputs" | "log"): void }>()

// RB-24: only a run shows what a block returns; a dry run executes nothing, it shows whether each block would run.
const NO_RESULTS_TEXT =
	"No results yet. Run the playbook to see what this block returns; a dry run shows only whether each block would run, as it runs nothing."
const NO_RESULT_TITLE = "This block has not run: there is no result yet"

interface PreRow {
	name: string
	label: string
	/** The value as text (a run input's value, a typed value, a block output's path); '' when there is none to show. */
	value: string
	/** Where the value comes from, as a short tag. */
	tag: string
	tagTone: "" | "pri" | "info" | "warn"
	/** Said under a value that only exists once an earlier block has run. */
	later: string
	bad: boolean
	warning: string
	optional: boolean
	fallback: string
}
interface Condition {
	key: string
	source: string
	verb: string
	word: string
	sentence: Sentence | null
}

const ctx = useBuilderContext()
const uid = useId()

const shown = computed(() => (props.tab === "log" && props.logTab ? "log" : "inputs"))
const def = computed(() => props.node.data.def)
const labels = computed<Record<string, string>>(() => ctx.nodeLabels?.value ?? {})
// the run inputs: a reactive record in the builder, read defensively (a bare context has none)
const entities = computed<Record<string, string>>(() => ctx.entities ?? {})
const alertId = computed<number | null>(() => ctx.launchedAlertId?.value ?? null)
// a change awaiting approval shows what the run recorded; before any result this is the canvas's own bindings
const bindings = computed(() => launchedInputs(props.node.data.result) ?? props.node.data.bindings ?? {})

/** A reopened run keeps its results but not the bindings it ran with: say so, never "not set" on every input. */
const notStored = computed(
	() => !!ctx.replayRunId?.value && !Object.keys(props.node.data.bindings ?? {}).length && (def.value.inputs || []).length > 0
)

const lead = computed(() =>
	alertId.value !== null ? `What this block will receive on alert #${alertId.value}.` : "What this block will receive from the run inputs typed in the Run pane."
)

const view = computed(() => labelSelectRows(def.value, inputRows(def.value, bindings.value, labels.value, entities.value), bindings.value))
const optionalUnset = computed(() => (notStored.value ? 0 : view.value.optionalUnset))
const sentence = computed(() => sentenceForNode(def.value, bindings.value, props.node.data.result, labels.value, entities.value))

/** Whether a run input's value is one the loaded alert offered for that entity type (else it was typed). */
function fromAlert(entity: string, value: string): boolean {
	if (alertId.value === null) return false
	const offered = ctx.candidatesFor?.(entity) ?? []
	return offered.some(c => c.value === value)
}

/** "← Block name:path" as its two parts (blockView bindingText), so the block is the tag and the path the value. */
function splitRef(text: string, prefix: string): { who: string; path: string } {
	const rest = text.startsWith(prefix) ? text.substring(prefix.length) : text // rb-allow-slice: drops the fixed "← " prefix
	const at = rest.lastIndexOf(":")
	return at < 0 ? { who: rest, path: "" } : { who: rest.substring(0, at), path: rest.substring(at + 1) } // rb-allow-slice: the two halves of "name:path"
}

function preRow(row: InputRow): PreRow {
	const out: PreRow = {
		name: row.name,
		label: row.label,
		value: "",
		tag: "",
		tagTone: "",
		later: "",
		bad: false,
		warning: row.warning ?? "",
		optional: row.optional === true,
		fallback: row.fallback ?? ""
	}
	if (row.kind === "entity") {
		const entity = row.text.startsWith("input:") ? row.text.substring(6) : row.text // rb-allow-slice: drops the fixed "input:" prefix
		if (row.value) {
			out.value = row.value
			const alert = fromAlert(entity, row.value)
			out.tag = alert ? "from the alert" : "typed"
			out.tagTone = alert ? "pri" : ""
		} else {
			out.value = "Not set"
			out.bad = true
			out.tag = `run input: ${entity}`
			out.warning = out.warning || "Set it in the Run pane, under Runs on."
		}
		return out
	}
	if (row.kind === "node") {
		const { who, path } = splitRef(row.text, "← ")
		out.value = path
		out.tag = `from ${who}`
		out.tagTone = "info"
		out.later = `Known once ${who} has run.`
		return out
	}
	if (row.kind === "item") {
		const { path } = splitRef(row.text, "← ")
		out.value = path
		out.tag = "from each item"
		out.tagTone = "info"
		out.later = "Set for each item of the loop, as the run reaches it."
		return out
	}
	if (row.kind === "literal") {
		out.value = row.text
		out.tag = "set on the block"
		return out
	}
	// unset, a missing block, an unknown run input: drawn as a problem, in its own words
	out.value = row.text
	out.bad = true
	return out
}
const rows = computed<PreRow[]>(() => (notStored.value ? [] : view.value.rows.map(preRow)))

// every endpoint change waits for an approval (CLAUDE.md "Playbooks"): the card's "Needs approval" badge, said in full
const needsApproval = computed(() => categoryOf(def.value) === "change")

/**
 * The branches the block hangs on: each incoming edge that carries a branch (True, False, On failure), and a plain
 * edge out of a Decision (taken when the Decision's condition was met). A plain edge out of any other block is the
 * flow's order, not a condition.
 */
const conditions = computed<Condition[]>(() => {
	const out: Condition[] = []
	const all = ctx.nodes?.value ?? []
	for (const e of ctx.edges?.value ?? []) {
		if (e.target !== props.node.id || e.source === START_ID || e.source === END_ID) continue
		const src = all.find(n => n.id === e.source)
		if (!src) continue
		const branch = normalizeBranch(e.branch)
		const isDecision = src.data.def.type === "decision"
		if (!branch && !isDecision) continue
		const name = labels.value[src.id] || src.data.def.label || src.id
		const s = isDecision ? sentenceForNode(src.data.def, src.data.bindings ?? {}, src.data.result, labels.value, entities.value) : null
		if (branch === "failure") out.push({ key: e.id, source: name, verb: "fails", word: "", sentence: null })
		else if (branch) out.push({ key: e.id, source: name, verb: "is", word: branch === "true" ? "True" : "False", sentence: s })
		else out.push({ key: e.id, source: name, verb: "has run and its condition was", word: "met", sentence: s })
	}
	return out
})

function editInBuild() {
	ctx.setMode("build")
	ctx.openBlockConfig?.(props.node.id)
}
</script>

<style scoped lang="scss">
.rb-pre {
	flex: 1 1 auto;
	min-height: 0;
	min-width: 0;
	display: flex;
	flex-direction: column;
}
.rb-pre-body {
	flex: 1 1 auto;
	overflow-y: auto;
	scrollbar-width: thin;
	scrollbar-color: var(--rb-line) transparent;
	font-size: 13px;
	line-height: 1.4;
}
.rb-pre-host {
	flex: 1 1 auto;
	min-height: 0;
	display: flex;
	flex-direction: column;
}
.rb-pre-lead,
.rb-pre-none {
	margin: 0;
	overflow-wrap: anywhere;
}
.rb-pre-foot {
	display: flex;
	align-items: flex-start;
	gap: 8px;
	margin: 0;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	> :first-child {
		flex: none;
		margin-top: 2px;
		color: var(--rb-fg-3);
	}
}
.rb-pre-sentence {
	padding: 8px 10px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
	background: var(--rb-raise);
	overflow-wrap: anywhere;
}
.rb-pre-rows {
	display: flex;
	flex-direction: column;
	margin: 0;
}
/* a key / value row (the board's .kv): the label on the left, the value and where it comes from on the right */
.rb-pre-row {
	display: flex;
	align-items: flex-start;
	justify-content: space-between;
	gap: 4px 10px;
	min-height: 26px;
	padding: 4px 0;
}
.rb-pre-k {
	flex: 0 1 auto;
	font-weight: 400;
	min-width: 72px;
	max-width: 45%;
	padding-top: 1px;
	overflow-wrap: anywhere;
}
.rb-pre-v {
	flex: 1 1 0;
	min-width: 0;
	margin: 0;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: flex-end;
	gap: 4px 6px;
	text-align: right;
}
.rb-pre-val {
	min-width: 0;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.rb-pre-tag {
	flex: 0 1 auto;
	max-width: 100%;
	overflow-wrap: anywhere;
	text-align: left;
}
.rb-pre-later {
	flex: 1 1 100%;
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-pre-bad,
.rb-pre-warn {
	display: inline-flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	color: var(--rb-ink-warning);
	overflow-wrap: anywhere;
	text-align: left;
	> :first-child {
		flex: none;
		margin-top: 2px;
	}
}
.rb-pre-warn {
	flex: 1 1 100%;
	justify-content: flex-end;
	font-size: 12px;
}
.rb-pre-cond {
	display: flex;
	align-items: flex-start;
	gap: 8px;
	padding: 8px 10px;
}
.rb-pre-cond-i {
	flex: none;
	margin-top: 1px;
	color: var(--rb-fg-3);
}
.rb-pre-cond-t {
	min-width: 0;
	display: flex;
	flex-direction: column;
	gap: 2px;
	overflow-wrap: anywhere;
}
</style>
