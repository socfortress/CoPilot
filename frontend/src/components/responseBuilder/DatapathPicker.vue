<template>
	<div ref="rootRef" class="rb-dp" role="dialog" :aria-label="dialogName" tabindex="-1" @keydown="onKey">
		<div class="rb-dp-bar">
			<button v-if="level === 'fields'" type="button" class="rb-dp-back" @click="toSources">
				<Icon name="carbon:chevron-left" :size="14" />
				Sources
			</button>
			<span :id="`${dpUid}-title`" class="rb-dp-title">{{ level === "sources" ? headTitle : visibleText(pickedName) }}</span>
			<button type="button" class="rb-dp-icon" title="Close" aria-label="Close" @click="emit('close')">
				<Icon name="carbon:close" :size="14" />
			</button>
		</div>

		<div class="rb-dp-search">
			<Icon name="carbon:search" :size="13" />
			<input v-model="search" type="text" class="rb-dp-search-input" :placeholder="searchPlaceholder" aria-label="Search datapaths" />
		</div>
		<label v-if="level === 'fields' && mode !== 'foreach'" class="rb-dp-toggle">
			<input v-model="typeOnly" type="checkbox" />
			Matching type only
		</label>

		<!-- level 1: where the value comes from -->
		<div v-if="level === 'sources'" class="rb-dp-list" role="listbox" :aria-labelledby="`${dpUid}-title`">
			<template v-for="group in sourceGroups" :key="group.key">
				<div v-if="group.rows.length" class="rb-dp-group">{{ group.label }}</div>
				<!-- PB-11: why this input takes no block's output, said once above the (disabled) block rows -->
				<p v-if="group.key === 'blocks' && closedHint && group.rows.length" :id="`${dpUid}-closed`" class="rb-dp-loop-note" data-test="dp-closed-note">
					<Icon name="carbon:information" :size="11" />
					<span>{{ closedHint }}</span>
				</p>
				<button
					v-for="row in group.rows"
					:key="row.key"
					type="button"
					class="rb-dp-row"
					:class="{ active: row.key === activeKey, disabled: row.disabled }"
					:disabled="row.disabled"
					:aria-describedby="row.closedBy ? `${dpUid}-closed` : undefined"
					role="option"
					@mouseenter="activeKey = row.key"
					@click="onSource(row)"
				>
					<span class="rb-dp-row-main">
						<span class="rb-dp-row-label"><bdi><Breakable :text="row.label" :marks /></bdi></span>
						<span v-if="row.subtitle" class="rb-dp-row-sub"><Breakable :text="row.subtitle" :marks /></span>
						<span v-if="row.value" class="rb-dp-row-val"><Breakable :text="row.value" :marks mono /></span>
					</span>
					<span class="rb-dp-row-tags">
						<!-- SB-26B: a Shuffle block of this run may give a Shuffle file's id; every other fetched source is refused -->
						<span v-if="row.fileOk" class="rb-dp-tag" :title="FILE_FROM_SHUFFLE_TITLE" data-test="dp-file-ok"><Icon name="carbon:checkmark" :size="11" /> {{ FILE_FROM_SHUFFLE_TAG }}</span>
						<!-- SB-26B: a Sub-playbook block's output is judged by the server on the expanded graph, so the picker refuses nothing there -->
						<span v-else-if="row.fileDeferred" class="rb-dp-tag muted" :title="FILE_FROM_SUBPLAYBOOK_TITLE" data-test="dp-file-deferred">
							{{ FILE_FROM_SUBPLAYBOOK_TAG }}
						</span>
						<span v-else-if="row.untrusted" class="rb-dp-tag warn" :title="row.fileTitle ?? untrustedTitle" data-test="dp-untrusted"><Icon name="carbon:warning-alt" :size="11" /> {{ untrustedTag }}</span>
						<!-- PB-11: this input takes no block's output at all (a change target, a Prompt's text, a datastore category) -->
						<span v-if="row.closedBy" class="rb-dp-tag muted" data-test="dp-closed">{{ CLOSED_ROW_TAG }}</span>
						<span v-else-if="row.disabled" class="rb-dp-tag muted">would create a loop</span>
						<Icon v-else-if="row.kind === 'block'" name="carbon:chevron-right" :size="14" />
					</span>
				</button>
				<!-- SB-16: why a loop over a workflow block's runs lists none of its steps (still loading, Shuffle failed...) -->
				<p v-if="group.key === 'item' && currentItemStepsHint" class="rb-dp-loop-note" data-test="dp-item-steps-hint">
					<Icon name="carbon:information" :size="11" />
					<span>Steps: {{ currentItemStepsHint }}</span>
				</p>
			</template>
			<div v-if="noSources" class="rb-dp-empty">{{ emptySourcesText }}</div>
		</div>

		<!-- level 2: a field of the chosen block (a list of multi-action cards, not a single-select listbox) -->
		<div v-else class="rb-dp-list">
			<p v-if="loopNote && (mode === 'foreach' || visibleLeaves.some(l => l.isList))" class="rb-dp-loop-note" data-test="foreach-note">
				<Icon name="carbon:information" :size="11" />
				<span>Run once per item: {{ loopNote }}</span>
			</p>
			<div v-for="(leaf, li) in visibleLeaves" :key="leaf.path" class="rb-dp-leaf" :class="{ active: leaf.path === activeKey }" @mouseenter="activeKey = leaf.path">
				<div class="rb-dp-leaf-head">
					<code :id="`${dpUid}-f-${li}`" class="rb-dp-leaf-path"><Breakable :text="leafLabel(leaf)" :marks mono /></code>
					<span class="rb-dp-pill">{{ visibleText(leaf.type || "value") }}</span>
					<span class="rb-dp-tag" :class="leaf.lastRun ? 'ok' : 'muted'">{{ leaf.lastRun ? "Last run" : "declared · no run yet" }}</span>
					<span v-if="leaf.isList && leaf.count != null" class="rb-dp-tag muted">{{ leaf.count }} items</span>
				</div>
				<!-- RB-7D: a for-each wrapper field's description, as the server words it (untrusted text, whole) -->
				<div v-if="leaf.description" class="rb-dp-desc" data-test="dp-leaf-desc">{{ visibleText(leaf.description) }}</div>
				<div v-if="leaf.unaddressable" class="rb-dp-note" data-test="dp-unaddressable">
					<Icon name="carbon:warning-alt" :size="11" />
					{{ UNADDRESSABLE_NOTE }}
				</div>
				<div v-if="leaf.lastRun && valueText(leaf)" class="rb-dp-val">
					<Breakable :text="valueText(leaf)" :marks mono />
				</div>
				<!-- RB-33: the row's actions are named by its datapath, so a repeated "Use this field" says which field -->
				<div class="rb-dp-leaf-actions" role="group" :aria-labelledby="`${dpUid}-f-${li}`">
					<template v-if="mode === 'foreach'">
						<button type="button" class="rb-dp-act primary" :disabled="leaf.unaddressable" @click="pickForeachList(pickedId, leaf.path)">
							<Icon name="carbon:repeat" :size="12" /> Loop over this list
						</button>
					</template>
					<template v-else-if="leaf.isList">
						<button type="button" class="rb-dp-act primary" :disabled="leaf.unaddressable" @click="pickWholeList(pickedId, leaf.path)">
							<Icon name="carbon:list" :size="12" /> Use whole list
						</button>
						<button
							v-for="f in leaf.itemFields || []"
							:key="f"
							type="button"
							class="rb-dp-act"
							:disabled="leaf.unaddressable"
							@click="pickFirstItemField(pickedId, leaf.path, f)"
						>
							First item's {{ visibleText(f) }}
						</button>
						<button v-if="!loopRefused" type="button" class="rb-dp-act" :disabled="leaf.unaddressable" @click="runOncePerItem(pickedId, leaf.path)">
							<Icon name="carbon:repeat" :size="12" /> Run once per item
						</button>
					</template>
					<template v-else>
						<button type="button" class="rb-dp-act primary" :disabled="leaf.unaddressable" @click="pickBlockField(pickedId, leaf.path)">
							<Icon name="carbon:checkmark" :size="12" /> Use this field
						</button>
					</template>
				</div>
			</div>
			<div v-if="!visibleLeaves.length" class="rb-dp-empty">{{ emptyFieldsText }}</div>

			<!-- SB-16: a workflow block's own result of each step, named by the keys the customer's workflow listing gives -->
			<template v-if="mode !== 'foreach' && pickedIsWorkflow && !typeOnly">
				<div class="rb-dp-group">Steps</div>
				<p v-if="!pickedSteps" class="rb-dp-loop-note" data-test="dp-steps-hint">
					<Icon name="carbon:information" :size="11" />
					<span>step_results: {{ pickedStepsHint }}</span>
				</p>
				<template v-else>
					<p v-if="pickedLoops" class="rb-dp-loop-note" data-test="dp-steps-row-note">
						<Icon name="carbon:information" :size="11" />
						<span>{{ ROW_STEPS_NOTE }}; items.N keeps an item's whole output</span>
					</p>
					<div
						v-for="(s, si) in visibleSteps"
						:key="`step:${s.key}`"
						class="rb-dp-leaf"
						:class="{ active: `step:${s.key}` === activeKey }"
						data-test="dp-step"
						:data-key="s.key"
						@mouseenter="activeKey = `step:${s.key}`"
					>
						<div class="rb-dp-leaf-head">
							<span class="rb-dp-step-label"><bdi :id="`${dpUid}-s-${si}`">{{ visibleText(s.label) }}</bdi></span>
							<code class="rb-dp-leaf-path">{{ s.key }}</code>
							<span v-if="pickedFileOk" class="rb-dp-tag" :title="FILE_FROM_SHUFFLE_TITLE" data-test="dp-step-file-ok">
								<Icon name="carbon:checkmark" :size="11" />
								{{ FILE_FROM_SHUFFLE_TAG }}
							</span>
							<span v-else class="rb-dp-tag warn" :title="pickedFileTitle ?? untrustedTitle" data-test="dp-step-untrusted">
								<Icon name="carbon:warning-alt" :size="11" />
								{{ untrustedTag }}
							</span>
						</div>
						<div v-if="s.sub" class="rb-dp-step-sub">{{ visibleText(s.sub) }}</div>
						<div v-if="s.duplicate" class="rb-dp-note" data-test="dp-step-duplicate">
							<Icon name="carbon:warning-alt" :size="11" />
							{{ STEP_DUPLICATE_LABEL }}
						</div>
						<div class="rb-dp-leaf-actions" role="group" :aria-labelledby="`${dpUid}-s-${si}`">
							<template v-if="pickedLoops">
								<button type="button" class="rb-dp-act primary" data-test="dp-step-first-item" @click="bindNode(pickedId, `items.0.${s.resultPath}`)">
									First item's result
								</button>
								<button type="button" class="rb-dp-act" data-test="dp-step-first-run" @click="bindNode(pickedId, `runs.0.${s.resultPath}`)">
									First run row's result
								</button>
								<button v-if="!loopRefused" type="button" class="rb-dp-act" data-test="dp-step-per-item" @click="runOncePerItem(pickedId, 'runs', s.resultPath)">
									<Icon name="carbon:repeat" :size="12" /> Run once per item
								</button>
							</template>
							<template v-else>
								<button type="button" class="rb-dp-act primary" data-test="dp-step-result" @click="pickStepField(s.key, 'result')">
									<Icon name="carbon:checkmark" :size="12" /> Use its result
								</button>
								<button type="button" class="rb-dp-act" data-test="dp-step-status" @click="pickStepField(s.key, 'status')">Its status</button>
								<button type="button" class="rb-dp-act" data-test="dp-step-label" @click="pickStepField(s.key, 'label')">Its label</button>
								<button type="button" class="rb-dp-act" data-test="dp-step-type" @click="typeStepField(s.key)">Type a field of its result</button>
							</template>
						</div>
					</div>
				</template>
			</template>

			<!-- CF-7: how the block ended, read whole (never in for-each mode, never of a Sub-playbook block) -->
			<template v-if="visibleMetaLeaves.length">
				<div class="rb-dp-group">Block result</div>
				<div
					v-for="(leaf, mi) in visibleMetaLeaves"
					:key="`meta:${leaf.path}`"
					class="rb-dp-leaf"
					:class="{ active: leaf.path === activeKey }"
					data-test="dp-block-result"
					@mouseenter="activeKey = leaf.path"
				>
					<div class="rb-dp-leaf-head">
						<code :id="`${dpUid}-m-${mi}`" class="rb-dp-leaf-path"><Breakable :text="leafLabel(leaf)" :marks mono /></code>
						<span class="rb-dp-pill">{{ visibleText(leaf.type || "value") }}</span>
						<span class="rb-dp-tag muted">Block result</span>
					</div>
					<div v-if="leaf.lastRun && valueText(leaf)" class="rb-dp-val">
						<Breakable :text="valueText(leaf)" :marks mono />
					</div>
					<div class="rb-dp-leaf-actions" role="group" :aria-labelledby="`${dpUid}-m-${mi}`">
						<button type="button" class="rb-dp-act primary" @click="pickBlockField(pickedId, leaf.path)">
							<Icon name="carbon:checkmark" :size="12" /> Use this field
						</button>
					</div>
				</div>
			</template>

			<!-- CF-8: reopened on the bound block, the binding's Optional switch and default (never for a for-each list) -->
			<OptionalBindingControl
				v-if="mode !== 'foreach' && input && boundBlockId() === pickedId"
				:node
				:input
				:name-prefix
				heading="If the block didn't run"
				class="rb-dp-optional"
				data-test="dp-optional"
			/>

			<!-- a hand-typed path, validated against the last run -->
			<div v-if="mode !== 'foreach'" class="rb-dp-custom">
				<div class="rb-dp-group">Custom path</div>
				<div class="rb-dp-custom-row">
					<Icon name="carbon:data-view-alt" :size="13" />
					<input ref="customInputRef" v-model="customPath" type="text" class="rb-dp-search-input" placeholder="e.g. last_analysis_stats.malicious" aria-label="Custom datapath" />
					<button
						type="button"
						class="rb-dp-act primary"
						:disabled="!customPath.trim() || customStar || customOutsideGrammar"
						aria-label="Use this custom path"
						@click="applyCustom"
					>
						Use
					</button>
				</div>
				<div v-if="customPath.trim()" class="rb-dp-custom-note" :class="{ warn: customStar || customOutsideGrammar }" data-test="dp-custom-note">
					<template v-if="customStar">The engine can't resolve "*" — use Run once per item instead</template>
					<template v-else-if="customOutsideGrammar">{{ CUSTOM_PATH_GRAMMAR_NOTE }}</template>
					<template v-else-if="customResult.resolves">resolves to: <code><Breakable :text="customResult.value" mono /></code></template>
					<template v-else>doesn't resolve in the last run (you can still use it)</template>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { MergedLeaf } from "./datapaths"
import type { StepKeyRow } from "./shuffleStepResults"
// The two-level datapath picker (D16, SOAR_BUILDER_DESIGN.md §5.6). Level 1 is where a value comes from —
// the run's inputs, the current for-each item, and the upstream blocks in run order (an untrusted output is
// tagged; a block downstream of this one is shown disabled, since picking it would loop). Level 2 is the
// chosen block's datapaths: its declared outputs (D13) merged with the paths discovered in its last run,
// each shown in full (`name:path`) with its type and real value. A list offers "Use whole list", "Use first
// item's <field>" and "Run once per item" — the last sets the block's for-each and binds the current item.
// It NEVER writes a "*": a whole list is the list's own path, a per-item loop is a for-each + ItemRef.
// Reuses the builder context's binding writers (useBuilder.ts is untouched); pure text rendering throughout.
import type { PlaybookNodeInputDef } from "@/types/playbooks.d"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { computed, nextTick, onMounted, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { actionIdentifier, compactValue } from "./blockView"
import Breakable from "./Breakable.vue"
import {
	ADDRESSABLE_PATH,
	blockDeclaredOutputs,
	blockResultLeaves,
	CUSTOM_PATH_GRAMMAR_NOTE,
	discoverPaths,
	indicatorKindsFor,
	matchesIndicator,
	mergeLeaves,
	shuffleFileSourceOk,
	shuffleFileSourceRefusal,
	sourceCandidates,
	UNADDRESSABLE_NOTE
} from "./datapaths"
import { isDeepMetaPath, isMetaPath } from "./failurePaths"
import OptionalBindingControl from "./OptionalBindingControl.vue"
import { scalarStr, validate } from "./resolvePath"
import { isShuffleWorkflow, SHUFFLE_APP_ID } from "./shuffle"
import { DATASTORE_UNTRUSTED_ID, isDatastoreIdInput } from "./shuffleDatastore"
import {
	FILE_FROM_SHUFFLE_TAG,
	FILE_FROM_SHUFFLE_TITLE,
	FILE_FROM_SUBPLAYBOOK_TAG,
	FILE_FROM_SUBPLAYBOOK_TITLE,
	FILE_UNTRUSTED_ID,
	fileShuffleRefusalText,
	isFileIdInput
} from "./shuffleFiles"
import { foreachNote, foreachRefusal, isShuffleForeachType } from "./shuffleForeach"
import { ROW_STEPS_NOTE, STEP_DUPLICATE_LABEL, stepKeyRowsFor, stepKeysHint } from "./shuffleStepResults"
import { CLOSED_ROW_TAG, closedSourceHint } from "./sourceRules"
import { stripHidden, visibleText } from "./untrustedText"

const props = withDefaults(
	defineProps<{
		node: FlowNode
		input?: PlaybookNodeInputDef | null
		mode?: "input" | "foreach"
		/** RB-33: the row word of the input it binds ("Argument", "Slot 1"), read before the input's label in the dialog's name. */
		namePrefix?: string | null
	}>(),
	{
		input: null,
		mode: "input",
		namePrefix: null
	}
)
const emit = defineEmits<{ close: [] }>()

const { nodes, edges, nodeLabels, entities, ENTITY_TYPES, onBindSelect, setNodeRefPath, setItemRefPath, setForeachNode, setForeachPath, cat } = useBuilderContext()
// CF-7: what every block's result exposes (block_status / block_error), and which of it stays trusted; [] when the
// node types are not loaded (fail closed).
const blockOutputs = computed(() => cat?.blockOutputs?.value ?? [])
const blockTrusted = computed(() => cat?.blockTrustedPaths?.value ?? [])
// D13/SB-7: a block run once per item outputs the server's for-each wrapper, not its own table
const foreachOutputs = computed(() => cat?.foreachOutputs?.value ?? [])

const NODE_PREFIX = "__node__:"
const ITEM_BINDING = "__item__"

const rootRef = ref<HTMLElement | null>(null)
const level = ref<"sources" | "fields">("sources")
const pickedId = ref<string>("")
const search = ref("")
const typeOnly = ref(false)
const customPath = ref("")
const activeKey = ref<string>("")
const customInputRef = ref<HTMLInputElement | null>(null)
// SB-16: the customer's Shuffle workflow listing (the catalogue Configure reads), for a workflow block's step keys
const listing = computed(() => cat?.model?.value ?? null)
const shuffleCust = computed(() => cat?.shuffleCustomer?.value ?? null)
// the catalogue's Shuffle app status (loading, error, not_configured, ready...), to say why no step is listed
const shuffleAppStatus = computed<string | undefined>(() => {
	const apps = listing.value?.apps
	return Array.isArray(apps) ? apps.find(a => a.id === SHUFFLE_APP_ID)?.status : undefined
})

// PB-11: an input the server refuses any block's output or current item for (a change action's host or IP, a Prompt's
// question or options, a datastore category: sourceRules.ts), as in BindingField; null when both stay open
const closedHint = computed(() =>
	props.mode !== "foreach" && props.input ? closedSourceHint(props.node.data.def.type, props.node.data.def.risk, props.input.name) : null
)
// The for-each picker opens straight to the blocks (it has no run inputs to choose). The input picker opens
// on its sources. A node already bound to a block jumps to that block's fields.
onMounted(() => {
	const bound = boundBlockId()
	// PB-11: an input that takes no block's output opens on its sources (every block closed there), never a block's fields
	if (props.mode !== "foreach" && !closedHint.value && bound && nodes.value.some(n => n.id === bound)) {
		pickedId.value = bound
		level.value = "fields"
	} else {
		level.value = "sources"
	}
	nextTick(() => rootRef.value?.focus?.())
})

function boundBlockId(): string {
	const b = props.input ? props.node.data.bindings[props.input.name] : null
	return b && typeof b === "object" && "node" in b ? String((b as { node: string }).node) : ""
}

// A change block, a Shuffle write or change block and "Recent runs of a Shuffle workflow" never run in a for-each (the
// server refuses them: change_in_foreach, shuffle_in_foreach, shuffle_runs_in_foreach), so the picker never offers
// "Run once per item" or the current-item source for one (SB-7: a Shuffle read block may loop, over at most 10 items).
// SB-9: a datastore read listing its category never loops either (its bindings are passed for that)
const loopRefused = computed(() => foreachRefusal(props.node.data.def.type, props.node.data.def.risk, props.node.data.bindings) !== null)
// SB-7: a Shuffle read block's loop is bounded; said wherever the picker offers to loop it (null for any other block)
const loopNote = computed(() => (loopRefused.value ? null : foreachNote(props.node.data.def.type)))
// SB-5: a datastore block's key or category refuses fetched data whatever its risk: the picker says so ahead of time
// SB-26: so does "Read a Shuffle file"'s file id (Shuffle doesn't scope a file id to an organization)
const refusesFile = computed(() => !!props.input && isFileIdInput(props.node.data.def.type, props.input.name))
const refusesHere = computed(() => refusesFile.value || (!!props.input && isDatastoreIdInput(props.node.data.def.type, props.input.name)))
const untrustedTag = computed(() => (refusesHere.value ? "Untrusted: refused here" : "Untrusted output"))
const untrustedTitle = computed(() => (refusesFile.value ? FILE_UNTRUSTED_ID : refusesHere.value ? DATASTORE_UNTRUSTED_ID : undefined))
/** SB-26B: whether a block's own output may give this Shuffle file id (a Shuffle block of this run, nothing fetched in it). */
function fileSourceOk(source: FlowNode | null | undefined): boolean {
	if (!refusesFile.value || props.mode === "foreach" || !source) return false
	return shuffleFileSourceOk(props.node, source, nodes.value, blockTrusted.value)
}
/** SB-26B: why a Shuffle block's output can't give this Shuffle file id (its own inputs fed, or it loops), else undefined. */
function fileSourceRefusalTitle(source: FlowNode | null | undefined): string | undefined {
	if (!refusesFile.value || props.mode === "foreach" || !source) return undefined
	const why = shuffleFileSourceRefusal(props.node, source, nodes.value, undefined, blockTrusted.value)
	return why ? fileShuffleRefusalText(why.kind) : undefined
}
/** SB-26B: a Sub-playbook block's output for this Shuffle file id: the server decides on the expanded graph. */
function fileSourceDeferred(source: FlowNode | null | undefined): boolean {
	return refusesFile.value && props.mode !== "foreach" && !!source && source.data.def.type === "subplaybook"
}
const headTitle = computed(() => (props.mode === "foreach" ? "Choose a list to loop over" : "Choose a datapath"))
// RB-33: the dialog names the input it binds (attribute text, never markup); ids unique per picker instance
const dpUid = `rb-dp-${useId()}`
const dialogName = computed(() => {
	if (props.mode === "foreach" || !props.input) return headTitle.value
	const prefix = props.namePrefix ? `${props.namePrefix} ` : ""
	return `${headTitle.value} for ${prefix}${visibleText(props.input.label || props.input.name)}`
})
const searchPlaceholder = "Search path or value"
const emptyFieldsText = computed(() => (props.mode === "foreach" ? "This block's output has no list to loop over yet." : "No fields yet — run the block, or type a custom path below."))
const marks = computed(() => (search.value.trim() ? [search.value.trim()] : []))
const pickedName = computed(() => nodeLabels.value[pickedId.value] ?? pickedId.value)

function matchesText(...parts: (string | undefined)[]): boolean {
	const q = search.value.trim().toLowerCase()
	if (!q) return true
	return parts.some(p => p && stripHidden(p).toLowerCase().includes(q))
}

// --- level 1: sources ---------------------------------------------------------
interface SourceRow {
	kind: "entity" | "item" | "block"
	key: string
	label: string
	subtitle?: string
	value?: string
	untrusted?: boolean
	disabled?: boolean
	entityKey?: string
	blockId?: string
	/** SB-16: an item row's ItemRef path (a step's result of the looped workflow block); '' for the whole item. */
	itemPath?: string
	/** SB-26B: a Shuffle block whose own output may give this Shuffle file id (tagged allowed, not refused). */
	fileOk?: boolean
	/** SB-26B: a Shuffle block that can't give it: why, as the refused tag's title (else the generic text). */
	fileTitle?: string
	/** SB-26B: a Sub-playbook block: "Checked when validated" (the server judges the expanded graph). */
	fileDeferred?: boolean
	/** PB-11: why this input takes no block's output (the row is disabled and tagged short; the sentence is said once above). */
	closedBy?: string
}

function subtitleFor(node: FlowNode): string {
	const ident = actionIdentifier({ def: node.data.def, bindings: node.data.bindings }, nodeLabels.value, entities)
	const label = node.data.def.label
	return ident && ident.kind !== "empty" && ident.text ? `${label} · ${ident.text}` : label
}

// SB-16: the current node loops over the runs (or items) of a Shuffle workflow block that itself runs once per item:
// only that block outputs the for-each wrapper (a workflow block that doesn't loop has no `runs` or `items`)
const loopSource = computed<FlowNode | null>(() => {
	const f = props.node.data.foreach
	const src = f ? nodes.value.find(n => n.id === f.node) : null
	if (!f || !src || !isShuffleWorkflow(src.data.def.type)) return null
	if (f.path !== "runs" && f.path !== "items") return null
	return src.data.foreach && isShuffleForeachType(src.data.def.type) ? src : null
})
const currentItemStepRows = computed<StepKeyRow[] | null>(() =>
	loopSource.value ? stepKeyRowsFor(listing.value, shuffleCust.value, loopSource.value.data.bindings.workflow_id) : null
)
const currentItemSteps = computed<StepKeyRow[]>(() => currentItemStepRows.value ?? [])
/** Why the Current item group lists no step of the looped workflow block (null: it lists them, or loops over no workflow). */
const currentItemStepsHint = computed<string | null>(() =>
	loopSource.value && !currentItemStepRows.value && !loopRefused.value && props.mode !== "foreach"
		? stepKeysHint(loopSource.value.data.bindings.workflow_id, shuffleAppStatus.value)
		: null
)

const sourceGroups = computed(() => {
	const groups: { key: string; label: string; rows: SourceRow[] }[] = []
	if (props.mode !== "foreach") {
		const inputs: SourceRow[] = ENTITY_TYPES.map((e): SourceRow => ({
			kind: "entity",
			key: `entity:${e.key}`,
			entityKey: e.key,
			label: e.label,
			value: (entities[e.key] || "").trim()
		})).filter(r => matchesText(r.label, r.value))
		groups.push({ key: "inputs", label: "Run inputs", rows: inputs })
		if (props.node.data.foreach && !loopRefused.value && !closedHint.value) {
			const item: SourceRow = { kind: "item", key: ITEM_BINDING, label: "Current item field" }
			// SB-16: looping over a workflow block's runs (or items), each step's result of the current item
			const steps = currentItemSteps.value.map(
				(st): SourceRow => ({
					kind: "item",
					key: `item-step:${st.key}`,
					label: st.label,
					subtitle: st.resultPath,
					itemPath: st.resultPath,
					untrusted: true
				})
			)
			groups.push({ key: "item", label: "Current item", rows: [item, ...steps].filter(r => matchesText(r.label, r.subtitle)) })
		}
	}
	const blocks: SourceRow[] = sourceCandidates(props.node, nodes.value, edges.value, blockTrusted.value)
		.map(c => ({
			kind: "block" as const,
			key: `block:${c.id}`,
			blockId: c.id,
			label: nodeLabels.value[c.id] ?? c.id,
			subtitle: subtitleFor(c.node),
			untrusted: c.untrusted,
			disabled: c.disabled || !!closedHint.value,
			closedBy: closedHint.value ?? undefined,
			fileOk: fileSourceOk(c.node),
			fileTitle: fileSourceRefusalTitle(c.node),
			fileDeferred: fileSourceDeferred(c.node)
		}))
		.filter(r => matchesText(r.label, r.subtitle))
	groups.push({ key: "blocks", label: "Blocks", rows: blocks })
	return groups
})
const noSources = computed(() => sourceGroups.value.every(g => !g.rows.length))
const emptySourcesText = computed(() => (search.value.trim() ? "No source matches your search." : "No other block to read from yet."))

function findSource(key: string): SourceRow | undefined {
	for (const g of sourceGroups.value) {
		const row = g.rows.find(r => r.key === key)
		if (row) return row
	}
	return undefined
}

// --- level 2: fields of the chosen block --------------------------------------
const pickedNode = computed<FlowNode | null>(() => nodes.value.find(n => n.id === pickedId.value) ?? null)

// SB-16: a Shuffle workflow block's steps, by the keys its listed workflow names (null: no listed workflow chosen)
const pickedIsWorkflow = computed(() => !!pickedNode.value && isShuffleWorkflow(pickedNode.value.data.def.type))
/** SB-26B: the picked block's step results may give this Shuffle file id (it is a Shuffle block of this run). */
const pickedFileOk = computed(() => fileSourceOk(pickedNode.value))
/** SB-26B: why the picked Shuffle block's step results can't give this Shuffle file id, else undefined. */
const pickedFileTitle = computed(() => fileSourceRefusalTitle(pickedNode.value))
const pickedSteps = computed<StepKeyRow[] | null>(() =>
	pickedIsWorkflow.value ? stepKeyRowsFor(listing.value, shuffleCust.value, pickedNode.value?.data.bindings.workflow_id) : null
)
/** The picked workflow block runs once per item: its output is the for-each wrapper (items, runs). */
const pickedLoops = computed(() => !!pickedNode.value?.data.foreach && isShuffleForeachType(pickedNode.value.data.def.type))
const visibleSteps = computed<StepKeyRow[]>(() => (pickedSteps.value ?? []).filter(st => matchesText(st.label, st.key, st.sub ?? undefined)))
const pickedStepsHint = computed(() => stepKeysHint(pickedNode.value?.data.bindings.workflow_id, shuffleAppStatus.value))
// the listing is read on demand (idempotent: Configure asks for it the same way when a Shuffle block is selected), for
// a picked workflow block and for a block looping over one's runs (its Current item step rows)
watch(
	() => pickedIsWorkflow.value || !!loopSource.value,
	on => {
		if (on) cat?.load?.("shuffle")
	},
	{ immediate: true }
)
const lastRunData = computed<unknown>(() => (pickedNode.value?.data.result as { data?: unknown } | null)?.data ?? null)

const leaves = computed<MergedLeaf[]>(() => {
	const n = pickedNode.value
	if (!n) return []
	// CF-7: a last-run key named like a block-result path is listed once, under "Block result"
	const discovered = discoverPaths(lastRunData.value).filter(l => !isMetaPath(l.path) && !isDeepMetaPath(l.path))
	let rows = mergeLeaves(blockDeclaredOutputs(n.data.def, n.data.foreach, foreachOutputs.value), discovered)
	if (props.mode === "foreach") rows = rows.filter(l => l.isList)
	return rows
})
const metaLeaves = computed<MergedLeaf[]>(() => {
	const n = pickedNode.value
	return n ? blockResultLeaves(n.data.def, blockOutputs.value, props.mode, n.data.result ?? null) : []
})

const indicatorKinds = computed(() => indicatorKindsFor(props.input))
function leafMatchesType(leaf: MergedLeaf): boolean {
	if (leaf.value === undefined || leaf.value === null) return false
	return indicatorKinds.value.some(k => matchesIndicator(leaf.value, k))
}

const visibleLeaves = computed<MergedLeaf[]>(() => {
	let rows = leaves.value
	if (typeOnly.value && props.mode !== "foreach") rows = rows.filter(leafMatchesType)
	const q = search.value.trim()
	if (q) rows = rows.filter(l => matchesText(l.path, l.value === undefined ? "" : scalarStr(l.value)))
	return rows
})
const visibleMetaLeaves = computed<MergedLeaf[]>(() => {
	let rows = metaLeaves.value
	if (typeOnly.value) rows = rows.filter(leafMatchesType)
	const q = search.value.trim()
	if (q) rows = rows.filter(l => matchesText(l.path, l.value === undefined ? "" : scalarStr(l.value)))
	return rows
})
/** Every level-2 row the keyboard moves over: the block's own fields, then its block result. */
const allLeaves = computed<MergedLeaf[]>(() => [...visibleLeaves.value, ...visibleMetaLeaves.value])

function leafLabel(leaf: MergedLeaf): string {
	return `${pickedName.value}:${leaf.path}`
}
function valueText(leaf: MergedLeaf): string {
	// The value is shown in full; its box scrolls (rb-cap) so a long value is never cut.
	return leaf.value === undefined || leaf.value === null ? "" : compactValue(leaf.value)
}

function onSource(row: SourceRow) {
	if (row.disabled) return
	if (row.kind === "block" && row.blockId) {
		pickedId.value = row.blockId
		level.value = "fields"
		search.value = ""
		activeKey.value = allLeaves.value[0]?.path ?? ""
		return
	}
	if (!props.input) return
	if (row.kind === "entity" && row.entityKey) {
		onBindSelect(props.node, props.input.name, row.entityKey)
		emit("close")
	} else if (row.kind === "item") {
		onBindSelect(props.node, props.input.name, ITEM_BINDING)
		setItemRefPath(props.node, props.input.name, row.itemPath ?? "")
		emit("close")
	}
}

// --- custom path --------------------------------------------------------------
const customStar = computed(() => customPath.value.includes("*"))
// PB-11: a path outside the server's grammar (validate.py _NODEREF_PATH) is refused there: never stored
const customOutsideGrammar = computed(() => {
	const path = customPath.value.trim()
	return !!path && !customStar.value && !ADDRESSABLE_PATH.test(path)
})
const customResult = computed(() => validate(lastRunData.value, customPath.value.trim()))
function applyCustom() {
	const path = customPath.value.trim()
	if (!path || customStar.value || customOutsideGrammar.value || !pickedId.value) return
	pickBlockField(pickedId.value, path)
}

// --- the writes (the stored binding is always {node, path} or a for-each + ItemRef; never a "*") ----------
// PB-11: a path the server's grammar refuses (validate.py `_NODEREF_PATH`) is never stored, whichever button asked
function addressable(path: string): boolean {
	return ADDRESSABLE_PATH.test(path)
}
function bindNode(id: string, path: string) {
	if (!props.input) return
	onBindSelect(props.node, props.input.name, `${NODE_PREFIX}${id}`)
	setNodeRefPath(props.node, props.input.name, path)
	emit("close")
}
function pickBlockField(id: string, path: string) {
	if (!addressable(path)) return
	bindNode(id, path)
}
// SB-16: a step's result, status or label of the picked workflow block
function pickStepField(key: string, field: "result" | "status" | "label") {
	bindNode(pickedId.value, `step_results.${key}.${field}`)
}
// SB-16: a field of a step's result is typed in Custom path (checked against the last run as any custom path is)
function typeStepField(key: string) {
	customPath.value = `step_results.${key}.result.`
	nextTick(() => customInputRef.value?.focus())
}
function pickWholeList(id: string, listPath: string) {
	if (!addressable(listPath)) return
	bindNode(id, listPath)
}
function pickFirstItemField(id: string, listPath: string, field: string) {
	const path = `${listPath}.0.${field}`
	if (!addressable(path)) return
	bindNode(id, path)
}
function runOncePerItem(id: string, listPath: string, field?: string) {
	if (!props.input || !addressable(listPath)) return
	// Order matters: setForeachNode seeds foreach.path='items', so setForeachPath must follow it; onBindSelect
	// then switches this input to the current item.
	setForeachNode(props.node, id)
	setForeachPath(props.node, listPath)
	onBindSelect(props.node, props.input.name, ITEM_BINDING)
	if (field) setItemRefPath(props.node, props.input.name, field)
	emit("close")
}
function pickForeachList(id: string, listPath: string) {
	if (!addressable(listPath)) return
	setForeachNode(props.node, id)
	setForeachPath(props.node, listPath)
	emit("close")
}

// --- navigation ---------------------------------------------------------------
function toSources() {
	level.value = "sources"
	search.value = ""
	activeKey.value = ""
}
function flatSourceKeys(): string[] {
	return sourceGroups.value.flatMap(g => g.rows.filter(r => !r.disabled).map(r => r.key))
}
function onKey(e: KeyboardEvent) {
	if (e.key === "Escape") {
		e.stopPropagation()
		emit("close")
		return
	}
	// The search and custom-path <input>s keep their native cursor keys: the picker's navigation only runs
	// when focus is on the dialog itself, so typing ← or → in a text field never jumps levels or loses the text.
	if ((e.target as HTMLElement | null)?.tagName === "INPUT") return
	const keys = level.value === "sources" ? flatSourceKeys() : allLeaves.value.map(l => l.path)
	const i = keys.indexOf(activeKey.value)
	if (e.key === "ArrowDown") {
		e.preventDefault()
		activeKey.value = keys[i < 0 ? 0 : Math.min(keys.length - 1, i + 1)] ?? keys[0] ?? ""
	} else if (e.key === "ArrowUp") {
		e.preventDefault()
		activeKey.value = keys[Math.max(0, i - 1)] ?? keys[0] ?? ""
	} else if (e.key === "ArrowRight" && level.value === "sources") {
		const row = findSource(activeKey.value)
		if (row && row.kind === "block") onSource(row)
	} else if (e.key === "ArrowLeft" && level.value === "fields") {
		toSources()
	} else if (e.key === "Enter") {
		e.preventDefault()
		if (level.value === "sources") {
			const row = findSource(activeKey.value)
			if (row) onSource(row)
		} else {
			const leaf = allLeaves.value.find(l => l.path === activeKey.value)
			if (leaf) onLeafPrimary(leaf)
		}
	}
}
function onLeafPrimary(leaf: MergedLeaf) {
	// PB-11: a key outside the path grammar is never picked: as a field, a whole list or a list to loop over
	if (leaf.unaddressable) return
	if (props.mode === "foreach") {
		pickForeachList(pickedId.value, leaf.path)
		return
	}
	if (leaf.isList) pickWholeList(pickedId.value, leaf.path)
	else pickBlockField(pickedId.value, leaf.path)
}
</script>

<style scoped lang="scss">
.rb-dp {
	position: absolute;
	inset: 0;
	z-index: 6;
	display: flex;
	flex-direction: column;
	min-width: 0;
	background: var(--rb-pane);
	color: var(--rb-fg);
	font-size: 13px;
	line-height: 1.35;
	&:focus {
		outline: none;
	}
}
.rb-dp-bar {
	display: flex;
	align-items: center;
	gap: 8px;
	min-height: 44px;
	padding: 6px 12px;
	border-bottom: 1px solid var(--rb-hair);
	.rb-dp-title {
		flex: 1;
		min-width: 0;
		overflow-wrap: anywhere;
		font: 600 13px/1.3 var(--rb-disp);
		color: var(--rb-fg);
	}
}
.rb-dp-back {
	display: inline-flex;
	align-items: center;
	gap: 2px;
	border: none;
	background: transparent;
	cursor: pointer;
	font-size: 12px;
	font-weight: 500;
	color: var(--rb-ink-primary);
	&:hover {
		text-decoration: underline;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
		border-radius: 3px;
	}
}
.rb-dp-icon {
	border: none;
	background: transparent;
	color: var(--rb-fg-2);
	cursor: pointer;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	width: 22px;
	height: 22px;
	padding: 0;
	border-radius: var(--rb-rs);
	&:hover {
		color: var(--rb-fg);
		background: var(--rb-fill);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-dp-search {
	display: flex;
	align-items: center;
	gap: 6px;
	margin: 10px 12px 0;
	min-height: 28px;
	padding: 3px 10px;
	border: 1px solid transparent;
	border-radius: var(--rb-r);
	background: var(--rb-fill);
	color: var(--rb-fg-3);
	&:focus-within {
		border-color: var(--primary-color);
	}
}
.rb-dp-search-input {
	flex: 1;
	min-width: 0;
	border: none;
	background: transparent;
	color: var(--rb-fg);
	font: inherit;
	&:focus {
		outline: none;
	}
	&::placeholder {
		color: var(--rb-fg-3);
		opacity: 1;
	}
}
.rb-dp-toggle {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	margin: 8px 12px 0;
	font-size: 12px;
	font-weight: 500;
	color: var(--rb-fg-2);
	cursor: pointer;
	input {
		accent-color: var(--primary-color);
	}
}
.rb-dp-list {
	flex: 1;
	min-height: 0;
	overflow-y: auto;
	scrollbar-width: thin;
	scrollbar-color: var(--rb-line) transparent;
	padding: 6px 8px 12px;
}
.rb-dp-group {
	margin: 10px 4px 4px;
	font-size: 11px;
	font-weight: 600;
	letter-spacing: 0.01em;
	color: var(--rb-fg-2);
}
.rb-dp-row {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	width: 100%;
	min-height: 34px;
	padding: 6px 8px;
	border: none;
	border-radius: var(--rb-r);
	background: transparent;
	color: inherit;
	font: inherit;
	text-align: left;
	cursor: pointer;
	&.active {
		background: var(--rb-fill);
	}
	&.disabled {
		cursor: not-allowed;
		opacity: 0.55;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -2px;
	}
}
.rb-dp-row-main {
	display: flex;
	flex-direction: column;
	gap: 1px;
	flex: 1 1 11em;
	min-width: 0;
}
.rb-dp-row-label {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 13px;
	font-weight: 600;
	color: var(--rb-fg);
}
.rb-dp-row-sub {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	color: var(--rb-fg-2);
}
.rb-dp-row-val {
	min-width: 0;
	overflow-wrap: anywhere;
	font-family: var(--rb-mono);
	font-size: 11px;
	color: var(--rb-fg-2);
}
.rb-dp-row-tags {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	justify-content: flex-end;
	gap: 5px;
	margin-left: auto;
	min-width: 0;
	color: var(--rb-fg-3);
}
.rb-dp-tag {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	min-height: 20px;
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	font-size: 11px;
	font-weight: 500;
	color: var(--rb-fg-2);
	&.warn {
		color: var(--rb-ink-warning);
	}
	&.ok {
		color: var(--rb-ink-primary);
	}
	&.muted {
		color: var(--rb-fg-2);
	}
}
/* one field: its path, type and state run on, its action sits at the end of the last line that has room */
.rb-dp-leaf {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 5px 7px;
	padding: 8px 10px;
	margin: 0 4px 6px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
	background: var(--rb-raise);
	&.active {
		border-color: var(--primary-color);
	}
}
.rb-dp-desc {
	min-width: 0;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	white-space: normal;
	overflow-wrap: anywhere;
}
.rb-dp-leaf-head { display: contents; }
.rb-dp-desc,
.rb-dp-val,
.rb-dp-step-sub,
.rb-dp-leaf > .rb-dp-note { flex: 1 1 100%; }
.rb-dp-leaf-path {
	min-width: 0;
	padding: 0;
	background: none;
	overflow-wrap: anywhere;
	font-family: var(--rb-mono);
	font-size: 12px;
	color: var(--rb-fg);
}
.rb-dp-pill {
	min-height: 20px;
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	font-size: 11px;
	font-weight: 500;
	color: var(--rb-fg-2);
}
.rb-dp-note {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	line-height: 1.4;
	color: var(--rb-ink-warning);
}
.rb-dp-loop-note {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	margin: 0 0 6px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	line-height: 1.4;
	color: var(--rb-fg-2);
}
.rb-dp-step-label {
	min-width: 0;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	font-size: 12px;
	font-weight: 600;
	color: var(--rb-fg);
}
.rb-dp-step-sub {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	color: var(--rb-fg-2);
}
.rb-dp-val {
	max-height: 120px; /* rb-cap: scrolls inside */
	overflow-y: auto;
	min-width: 0;
	padding: 5px 8px;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	font-family: var(--rb-mono);
	font-size: 11px;
	color: var(--rb-fg-2);
}
.rb-dp-leaf-actions {
	display: flex;
	flex-wrap: wrap;
	justify-content: flex-end;
	gap: 6px;
	margin-left: auto;
	min-width: 0;
}
.rb-dp-act {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-height: 22px;
	padding: 1px 8px;
	border: 1px solid transparent;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	cursor: pointer;
	font: 500 12px/1.2 var(--font-family);
	color: var(--rb-fg);
	overflow-wrap: anywhere;
	min-width: 0;
	&.primary {
		background: color-mix(in srgb, var(--primary-color) 14%, transparent);
		color: var(--rb-ink-primary);
	}
	&:hover:not(:disabled) {
		background: color-mix(in srgb, var(--rb-fg) 14%, transparent);
	}
	&:disabled {
		cursor: not-allowed;
		opacity: 0.5;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-dp-empty {
	padding: 10px 8px;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-dp-optional {
	margin: 10px 4px 0;
}
.rb-dp-custom {
	margin: 10px 4px 0;
	padding-top: 10px;
	border-top: 1px solid var(--rb-hair);
	> .rb-dp-group { margin: 0 0 6px; }
}
.rb-dp-custom-row {
	display: flex;
	align-items: center;
	gap: 6px;
	min-height: 28px;
	padding: 3px 10px;
	border: 1px solid transparent;
	border-radius: var(--rb-r);
	background: var(--rb-fill);
	color: var(--rb-fg-3);
	&:focus-within {
		border-color: var(--primary-color);
	}
}
.rb-dp-custom-note {
	margin-top: 4px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	code {
		font-family: var(--rb-mono);
		color: var(--rb-fg);
	}
	&.warn {
		color: var(--rb-ink-warning);
	}
}
</style>
