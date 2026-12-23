<template>
	<div class="rbc-fld rb-bf" :class="{ 'rb-bf--open': open }">
		<div class="rb-bf-label">
			<!-- RB-33: the row word (an argument's "Argument", a Format slot's "Slot 1") read before the label, never shown -->
			<span v-if="prefixText" :id="prefixId" hidden>{{ prefixText }}</span>
			<span :id="nameId" class="rbc-lb rb-bf-name">{{ visibleText(input.label || input.name) }}</span>
			<span :id="reqId" class="rb-bf-req" :class="{ required: input.required }">{{ input.required ? "Required" : "Optional" }}</span>
			<span class="rb-bf-chip" :title="kindOf(input)">{{ typeChip }}</span>
			<!-- what stands behind the field (its explanations; a typed value's other sources): opened from here, or from
			     the compact control of a bound value -->
			<button
				v-if="hasMore && !bound"
				:id="toggleId"
				type="button"
				class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-bf-toggle"
				:class="{ 'rbc-btn--on': open }"
				:title="toggleWord"
				:aria-labelledby="idList(toggleWordId, labelledBy)"
				:aria-expanded="open ? 'true' : 'false'"
				:aria-controls="moreId"
				data-test="bf-more-toggle"
				@click="open = !open"
			>
				<Icon :name="isBindable ? 'carbon:link' : 'carbon:information'" :size="14" />
			</button>
			<span :id="toggleWordId" hidden>{{ toggleWord }}</span>
		</div>

		<!-- a bindable input (an entity, or a free-text value) -->
		<template v-if="isBindable">
			<!-- bound: one compact control saying where the value comes from and what it reads; it opens the source choice -->
			<button
				v-if="bound"
				:id="summaryId"
				type="button"
				class="rbc-inp rbc-inp--v rb-bf-summary"
				:aria-labelledby="idList(labelledBy, summaryId)"
				:aria-describedby="describedIds"
				:aria-expanded="open ? 'true' : 'false'"
				:aria-controls="moreId"
				data-test="bf-summary"
				@click="open = !open"
			>
				<Icon name="carbon:link" :size="14" class="rb-bf-summary-link" />
				<span class="rbc-tag rbc-tag--pri rb-bf-summary-src">{{ sourceWord }}</span>
				<span class="rb-bf-reads">
					<code><Breakable :text="readsText" mono /></code>
				</span>
				<Icon name="carbon:chevron-down" :size="14" class="rb-bf-summary-chev" />
			</button>
			<!-- Value: a typed literal, the filled field itself -->
			<n-input
				v-else
				size="small"
				type="textarea"
				:autosize="{ minRows: 1, maxRows: 8 }"
				:value="literalValue(node, input.name)"
				:placeholder="input.placeholder || 'custom value'"
				:input-props="{ 'aria-labelledby': labelledBy, 'aria-describedby': describedIds }"
				@update:value="v => setLiteral(node, input.name, v)"
			/>
		</template>

		<!-- fixed choice (e.g. an event-search time range) -->
		<n-select
			v-else-if="input.kind === 'select'"
			v-select-label="{ labelledby: labelledBy, describedby: describedIds, expanded: menuOpen }"
			size="small"
			v-bind="WIDE_SELECT"
			:value="literalValue(node, input.name) || null"
			:options="selectOptions"
			:placeholder="input.placeholder || 'select'"
			@update:value="v => setLiteral(node, input.name, v)"
			@update:show="menuOpen = $event"
		/>

		<!-- a picked value (event source / assignee / tag), with a typed fallback where allowed -->
		<template v-else-if="input.picker">
			<n-select
				v-select-label="{ labelledby: labelledBy, describedby: describedIds, expanded: menuOpen }"
				size="small"
				v-bind="WIDE_SELECT"
				:value="literalValue(node, input.name) || null"
				:options="pickerOptions"
				:loading="!!pickers?.loading"
				filterable
				:tag="pickerTaggable"
				:placeholder="pickerHint"
				clearable
				:input-props="{ 'aria-labelledby': labelledBy, 'aria-describedby': describedIds }"
				@update:value="v => setLiteral(node, input.name, v || '')"
				@update:show="menuOpen = $event"
			>
				<!-- RB-11: an open, empty menu says why (no customer yet, the list couldn't be loaded, none yet, or no match) -->
				<template #empty>
					<span class="rb-bf-empty">{{ visibleText(emptyMenuText) }}</span>
				</template>
			</n-select>
			<!-- RB-11: no customer yet, a list that couldn't be loaded (Retry), an empty one, or one cut at the server's cap -->
			<div v-if="note" :id="noteId" :class="note.tone === 'warn' ? 'rb-bf-warn' : 'rb-bf-help'" role="status" data-test="bf-picker-note">
				{{ visibleText(note.text) }}
				<button v-if="note.retry" type="button" class="rbc-btn rbc-btn--ter rbc-btn--s rb-bf-pick rb-bf-retry" data-test="bf-picker-retry" @click="retryPickers">
					<Icon name="carbon:renew" :size="12" />
					Retry
				</button>
			</div>
		</template>

		<!-- a plain typed value -->
		<n-input
			v-else
			size="small"
			type="textarea"
			:autosize="{ minRows: 1, maxRows: 8 }"
			:value="literalValue(node, input.name)"
			:placeholder="input.placeholder || ''"
			:input-props="{ 'aria-labelledby': labelledBy, 'aria-describedby': describedIds }"
			@update:value="v => setLiteral(node, input.name, v)"
		/>

		<!-- RB-17D: fetched data where the chosen Shuffle action sends the request (or who receives it): the run refuses
		     it, said while building in the engine's own words; the origin block's name is untrusted text -->
		<div v-if="isBindable && destinationRow" :id="refusalId" class="rb-bf-warn rb-bf-refusal" role="alert" data-test="bf-destination-refusal">
			{{ DESTINATION_UNTRUSTED_WHY }} {{ destinationRefusalText(destinationRow.input) }} From
			<code>{{ visibleText(destinationRow.origin.name) }}</code>.
		</div>

		<!-- behind the field: what it accepts and is for, and, for a bindable input, where its value comes from (kept in
		     the page while closed, so the controls stay described by these lines) -->
		<div v-show="open" :id="moreId" class="rb-bf-more" data-test="bf-more">
			<div v-if="acceptsLine" :id="acceptsId" class="rb-bf-accepts">Accepts: {{ visibleText(acceptsLine) }}</div>
			<div v-if="input.help" :id="helpId" class="rb-bf-help">{{ visibleText(input.help) }}</div>

			<template v-if="isBindable">
				<!-- RB-33: each input's switch is named by its own label ("<label> value source") -->
				<span :id="sourceWordId" hidden>{{ VALUE_SOURCE_WORD }}</span>
				<div class="rbc-seg rb-bf-source" role="group" :aria-labelledby="idList(labelledBy, sourceWordId)">
					<!-- SB-5: a source closed by the datastore rule stays focusable (aria-disabled), its reason on screen below -->
					<button
						v-for="s in SOURCES"
						:key="s.value"
						type="button"
						class="rbc-seg-opt"
						:aria-pressed="source === s.value ? 'true' : 'false'"
						:disabled="!sourceEnabled(s.value) && !ruleClosed(s.value)"
						:aria-disabled="ruleClosed(s.value) ? 'true' : undefined"
						:aria-describedby="ruleClosed(s.value) ? ruleHintId : undefined"
						:title="sourceEnabled(s.value) ? '' : disabledHintFor(s.value)"
						@click="pickSource(s.value)"
					>
						{{ s.label }}
					</button>
				</div>
				<div v-if="literalOrEntity" :id="ruleHintId" class="rb-bf-help" data-test="bf-literal-or-entity">
					{{ closedHint }}.
				</div>
				<!-- SB-26: a Shuffle file is chosen while building the playbook: never a run input or the current item -->
				<div v-else-if="fileIdOnly" :id="ruleHintId" class="rb-bf-help" data-test="bf-file-id-only">
					{{ FILE_SOURCE_HINT }}.
				</div>

				<!-- Run input: one of the alert's entities -->
				<n-select
					v-if="source === 'entity'"
					v-select-label="{ labelledby: labelledBy, describedby: describedIds, expanded: menuOpen }"
					size="small"
					v-bind="WIDE_SELECT"
					:value="entityValue"
					:options="entityOptions"
					placeholder="Pick a run input"
					@update:value="v => onBindSelect(node, input.name, v)"
					@update:show="menuOpen = $event"
				/>

				<!-- Block output: open the two-level datapath picker (D16) -->
				<template v-else-if="source === 'node'">
					<button
						:id="pickBtnId"
						type="button"
						class="rbc-btn rbc-btn--ter rb-bf-pick"
						:aria-labelledby="idList(pickBtnId, labelledBy)"
						@click="datapathPickerOpen = true"
					>
						<Icon name="carbon:data-view-alt" :size="14" />
						{{ nodeRefPath(node, input.name) ? "Change datapath" : "Choose a datapath" }}
					</button>
					<!-- CF-8: read a default when the block didn't run (only where the server allows it) -->
					<OptionalBindingControl :node :input :name-prefix="prefixText" />
				</template>

				<!-- Current item: a field of the list this block loops over -->
				<template v-else-if="source === 'item'">
					<span :id="itemWordId" hidden>{{ ITEM_FIELD_WORD }}</span>
					<n-input
						size="small"
						:value="itemRefPath(node, input.name)"
						placeholder="item field (blank = whole item), e.g. ip"
						:input-props="{ 'aria-labelledby': idList(labelledBy, itemWordId), 'aria-describedby': describedIds }"
						@update:value="v => setItemRefPath(node, input.name, v)"
					/>
				</template>
			</template>
		</div>
		<!-- the datapath picker covers the block's settings while it is open (outside the fold: it is its own layer) -->
		<DatapathPicker v-if="isBindable && source === 'node' && datapathPickerOpen" :node :input :name-prefix="prefixText" @close="datapathPickerOpen = false" />
	</div>
</template>

<script setup lang="ts">
// One input of a block (D15; the Console look's board A2): its label with "required" / "optional" and its type
// as small words, then ONE compact control: the field itself for a typed value, a fixed choice or a pick list; for
// a bound value, a control saying where it comes from and what it reads. What stands behind the field opens in
// place from that control (or from the small button at the label's end): what it accepts, its help, and the
// Source choice (Run input | Block output | Current item | Value) with its pickers, unchanged. Pick lists (event
// source, assignee, alert tag) are fed from GET /pickers through the parent. Nothing is cut: help and values wrap,
// the Value editor is an autosize textarea. Reuses the builder context's binding writers so useBuilder.ts stays
// untouched.
import type { Pickers } from "./pickerNotes"
import type { PlaybookNodeInputDef } from "@/types/playbooks.d"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { NInput, NSelect } from "naive-ui"
import { computed, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { acceptsText, kindOf } from "./actionDoc"
import { bindingText } from "./blockView"
import Breakable from "./Breakable.vue"
import DatapathPicker from "./DatapathPicker.vue"
import { DESTINATION_UNTRUSTED_WHY, destinationRefusalText, refusedDestination } from "./datapaths"
import { fieldNamePrefix, ITEM_FIELD_WORD, VALUE_SOURCE_WORD } from "./fieldNames"
import { optionSelectOptions } from "./labels"
import OptionalBindingControl from "./OptionalBindingControl.vue"
import { isOptionalRef } from "./optionalBindings"
import { pickerNote, pickerPlaceholder } from "./pickerNotes"
import { idList, vSelectLabel } from "./selectLabel"
import { WIDE_SELECT } from "./selectMenu"
import { DATASTORE_MODE_LIST_CLOSED_SUFFIX, datastoreModeOptionDisabled } from "./shuffleDatastore"
import { FILE_SOURCE_HINT, isFileIdInput } from "./shuffleFiles"
import { foreachRefusal } from "./shuffleForeach"
import { closedSourceHint } from "./sourceRules"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	input: PlaybookNodeInputDef
	node: FlowNode
	pickers?: Pickers | null
	/** The id of a note about the typed value (e.g. what the server would refuse in it), read with the value's box. */
	describedBy?: string | null
	/**
	 * RB-17D: the chosen Shuffle action's `destination_inputs` (names only), passed for an `arg.<name>` binding: fetched
	 * data bound to one is refused by the run on a block type that judges destinations.
	 */
	destinationInputs?: readonly string[]
	/** RB-33: the row word read before the label ("Argument"); by default "Slot N" for a Format block's value slots. */
	namePrefix?: string | null
}>()

// RB-33: every control is named by the visible label (`.rb-bf-name`), its row word first where rows repeat, and described
// by the text around it (accepts, help, picker note, destination refusal); ids unique per instance (useId)
const bfUid = useId()
const nameId = `rb-bf-name-${bfUid}`
const reqId = `rb-bf-req-${bfUid}`
const prefixId = `rb-bf-prefix-${bfUid}`
const sourceWordId = `rb-bf-source-${bfUid}`
const itemWordId = `rb-bf-item-${bfUid}`
const acceptsId = `rb-bf-accepts-${bfUid}`
const helpId = `rb-bf-help-${bfUid}`
const noteId = `rb-bf-note-${bfUid}`
const refusalId = `rb-bf-refusal-${bfUid}`
const pickBtnId = `rb-bf-pick-${bfUid}`
const summaryId = `rb-bf-summary-${bfUid}`
const toggleId = `rb-bf-toggle-${bfUid}`
const toggleWordId = `rb-bf-toggle-word-${bfUid}`
const moreId = `rb-bf-more-${bfUid}`
/** Whether the shown select's menu is open (one select renders at a time). */
const menuOpen = ref(false)
const prefixText = computed(() => props.namePrefix ?? fieldNamePrefix(props.node.data.def.type, props.input.name))
const labelledBy = computed(() => idList(prefixText.value && prefixId, nameId) ?? nameId)

const {
	ENTITY_TYPES,
	entities,
	nodeLabels,
	bindingSelectValue,
	bindingOptions,
	onBindSelect,
	literalValue,
	setLiteral,
	nodeRefPath,
	itemRefPath,
	setItemRefPath
} = useBuilderContext()

// RB-17D: the graph, read through the context as a whole (spec mocks may leave these out), for the destination warning
const graphCtx = useBuilderContext()
const destinationRow = computed(() => {
	const names = props.destinationInputs ?? []
	if (!names.length) return null
	const blockRef = graphCtx.blockRef
	const rows = refusedDestination(
		props.node,
		graphCtx.nodes?.value ?? [],
		id => (blockRef ? blockRef(id) : undefined),
		graphCtx.cat?.blockTrustedPaths?.value ?? [],
		names
	)
	return rows.find(r => r.input === props.input.name) ?? null
})

// D16: the Block-output source opens the two-level datapath picker (replacing D15's temporary block +
// path selects). v-if-gated and closed by default, so BindingField's own specs never mount the picker.
const datapathPickerOpen = ref(false)

type Source = "entity" | "node" | "item" | "literal"
const SOURCES: { value: Source; label: string; disabledHint: string }[] = [
	{ value: "entity", label: "Run input", disabledHint: "" },
	{ value: "node", label: "Block output", disabledHint: "No other block to read from" },
	{ value: "item", label: "Current item", disabledHint: "Only when this block runs For each" },
	{ value: "literal", label: "Value", disabledHint: "" }
]

const NODE_PREFIX = "__node__:"
const ITEM_BINDING = "__item__"

const typeChip = computed(() => {
	if (props.input.kind === "entity") return props.input.entity_type || "Value"
	if (props.input.kind === "select") return "Choice"
	return "Text"
})
const acceptsLine = computed(() => {
	const text = acceptsText(props.input)
	return text === "Any value" ? "" : text
})
// A bindable input shows the Source control (Run input | Block output | Current item | Value): every entity
// input, and every free-text value (a literal that is not a fixed choice or a pick list) — so `command` and
// `query` can be routed from an upstream block, which is what the taint warning is built to catch. A literal
// already holding a NodeRef/ItemRef then renders as that binding instead of an empty field (fixes a loaded
// template's binding being shown blank and clobbered on the first keystroke).
const isBindable = computed(() => props.input.kind === "entity" || (props.input.kind === "literal" && !props.input.picker))

// --- entity source control ----------------------------------------------------
const source = computed<Source>(() => {
	const v = bindingSelectValue(props.node, props.input.name)
	if (v === "__literal__") return "literal"
	if (v === ITEM_BINDING) return "item"
	if (v.startsWith(NODE_PREFIX)) return "node"
	return "entity"
})
/** The "From a node" options of the binding menu (value `__node__:<id>`). */
const nodeOptions = computed(() => {
	const group = bindingOptions(props.node).find(o => (o as { key?: string }).key === "__nodes__") as
		| { children?: { label: string; value: string }[] }
		| undefined
	return group?.children ?? []
})
const entityOptions = computed(() => {
	const want = props.input.entity_type
	const list = want ? ENTITY_TYPES.filter(e => e.key === want) : ENTITY_TYPES
	const types = list.length ? list : ENTITY_TYPES
	return types.map(e => ({ label: `${e.label} (${e.placeholder})`, value: e.key }))
})
const entityValue = computed(() => {
	const v = bindingSelectValue(props.node, props.input.name)
	return v.startsWith(NODE_PREFIX) || v === ITEM_BINDING || v === "__literal__" ? null : v
})
// SB-5: an input that takes a typed value or an alert entity only (a datastore block's category): never a block's output
// or the current item, which the server refuses (literal_or_entity_only). PB-11: also a Prompt's question and options,
// and a change action's host or IP (change_target_binding), each with its own sentence (sourceRules.ts)
const closedHint = computed(() => closedSourceHint(props.node.data.def.type, props.node.data.def.risk, props.input.name))
const literalOrEntity = computed(() => closedHint.value !== null)
// SB-26: "Read a Shuffle file"'s file id is chosen while building the playbook: typed or picked (a block's output is
// judged by its taint, and refused when it is fetched data), never an alert entity or the current item
const fileIdOnly = computed(() => isFileIdInput(props.node.data.def.type, props.input.name))
/** A value bound to a run input, a block's output or the current item: shown as one compact control, never as a field. */
const bound = computed(() => isBindable.value && source.value !== "literal")
/** The source's word on the compact control (the Source switch's own labels). */
const sourceWord = computed(() => SOURCES.find(s => s.value === source.value)?.label ?? "")
// RB-2D: why this block can't loop over a list (a Decision, Prompt, Join or Sub-playbook, a change action, ...), or null:
// a loop the server refuses has no current item to read, as in the datapath picker
const loopRefusal = computed(() => foreachRefusal(props.node.data.def.type, props.node.data.def.risk, props.node.data.bindings))
/** Whether a rule (the datastore's or the file id's) closes this source for this input. */
function ruleCloses(s: Source): boolean {
	return (literalOrEntity.value && (s === "node" || s === "item")) || (fileIdOnly.value && (s === "entity" || s === "item"))
}
function sourceEnabled(s: Source): boolean {
	// The selected source always stays enabled: a NodeRef to a block that is now downstream (a cycle, which the pickers
	// no longer offer) still reads as "From a node", so the analyst can change or clear it.
	if (ruleCloses(s)) return source.value === s
	if (s === "node") return source.value === "node" || nodeOptions.value.length > 0
	if (s === "item") return !!props.node.data.foreach && (loopRefusal.value === null || source.value === "item")
	return true
}
// SB-5: a source the datastore rule closes (not merely unavailable here): aria-disabled, described by the visible hint
const ruleHintId = `rb-bf-rule-${useId()}`
function ruleClosed(s: Source): boolean {
	return ruleCloses(s) && !sourceEnabled(s)
}
function disabledHintFor(s: Source): string {
	if (closedHint.value !== null && (s === "node" || s === "item")) return closedHint.value
	if (fileIdOnly.value && (s === "entity" || s === "item")) return FILE_SOURCE_HINT
	if (s === "item" && props.node.data.foreach && loopRefusal.value) return loopRefusal.value
	return SOURCES.find(x => x.value === s)?.disabledHint ?? ""
}
// --- what stands behind the field ------------------------------------------------
/** Whether the field has anything behind it: a Source choice (a bindable input), or what it accepts and its help. */
const hasMore = computed(() => isBindable.value || !!acceptsLine.value || !!props.input.help)
/** The name of the small button at the label's end ("<label> value source" for a bindable input, else its details). */
const toggleWord = computed(() => (isBindable.value ? "Choose where the value comes from:" : "About this input:"))
/**
 * It starts open only where something there needs the analyst: a block output with no datapath chosen yet, or a
 * source a rule closes for this input (the reason is in there). Otherwise the field stays one control.
 */
function needsAttention(): boolean {
	if (!bound.value) return false
	if (ruleCloses(source.value)) return true
	return source.value === "node" && !nodeRefPath(props.node, props.input.name)
}
const open = ref(needsAttention())
// the same field instance serves the next block's input of that name: start over with it
watch(
	() => props.node.id,
	() => {
		open.value = needsAttention()
		datapathPickerOpen.value = false
	}
)

function defaultEntity(): string {
	const want = props.input.entity_type
	if (want && ENTITY_TYPES.some(e => e.key === want)) return want
	return ENTITY_TYPES[0]?.key ?? "ip"
}
function pickSource(s: Source) {
	if (!sourceEnabled(s)) return
	if (s === source.value) return
	open.value = true
	if (s === "entity") onBindSelect(props.node, props.input.name, defaultEntity())
	else if (s === "node") onBindSelect(props.node, props.input.name, nodeOptions.value[0]?.value ?? "__literal__")
	else if (s === "item") onBindSelect(props.node, props.input.name, ITEM_BINDING)
	else onBindSelect(props.node, props.input.name, "__literal__")
}
// What the control reads, after its source's word: "host", "create_case_1 › case_id", an item's field. bindingText's
// text without its "input:" / "← " (the tag beside it says that part).
// CF-8: an optional binding also says what it reads when its block didn't run, whole
const readsText = computed(() => {
	const b = props.node.data.bindings[props.input.name]
	const view = bindingText(b, nodeLabels.value, entities)
	const text = compactRead(view.text)
	if (!isOptionalRef(b)) return text
	return `${text} · if not run: ${view.fallback || "(empty text)"}`
})

function compactRead(text: string): string {
	if (source.value === "entity") return text.replace(/^input:/, "")
	const m = /^← (.*):([^:]*)$/s.exec(text)
	if (!m) return text
	if (source.value === "item") return m[2] || "whole item"
	return m[2] ? `${m[1]} › ${m[2]}` : m[1]
}

// --- fixed choice --------------------------------------------------------------
// SB-9: a datastore read looping over a list never lists its category, so that option is closed while it loops (a
// current list value stays selected, beside DatastoreFieldNotes' warning and Advanced's "Stop looping")
const selectOptions = computed(() =>
	optionSelectOptions(props.input.options, props.input.option_labels).map(o =>
		datastoreModeOptionDisabled(props.node.data.def.type, props.input.name, props.node.data.foreach, o.value)
			? { ...o, label: `${o.label}${DATASTORE_MODE_LIST_CLOSED_SUFFIX}`, disabled: true }
			: o
	)
)

// --- pickers (event source / assignee / alert tag) -----------------------------
// Every option label is backend data, so it goes through visibleText (bidi / zero-width neutralisation);
// the stored value stays the raw name. assignee is strict (it must name a real user Assign alert accepts);
// event_source and alert_tag are taggable — the backend documents both as a hint the analyst may type past.
const pickerKind = computed(() => props.input.picker || "")
const TAGGABLE_PICKERS: ReadonlySet<string> = new Set(["alert_tag", "event_source"])
const pickerTaggable = computed(() => TAGGABLE_PICKERS.has(pickerKind.value))
const pickerOptions = computed(() => {
	const p = props.pickers
	if (!p) return []
	if (pickerKind.value === "event_source")
		return p.event_sources.map(s => ({ label: visibleText(s.enabled ? s.name : `${s.name} (disabled)`), value: s.name }))
	if (pickerKind.value === "assignee") return p.assignees.map(a => ({ label: visibleText(`${a.username} · ${a.role}`), value: a.username }))
	if (pickerKind.value === "alert_tag") return p.tags.map(t => ({ label: visibleText(t), value: t }))
	return []
})
// RB-11: what the picker says of its list (pickerNotes): no customer yet (assignees included, never a silent empty
// select), a list the server couldn't read (never "none yet"), an empty one, or one cut at the server's cap
const note = computed(() => pickerNote(pickerKind.value, props.pickers, pickerOptions.value.length))
const pickerHint = computed(() => visibleText(pickerPlaceholder(pickerKind.value, props.pickers)))
// a list with options that shows an empty menu is filtered to nothing: "no match", never "nothing to pick"
const emptyMenuText = computed(() => {
	if (pickerOptions.value.length > 0) return pickerKind.value === "assignee" ? "No analyst matches" : "No match"
	return note.value?.text ?? "Nothing to pick"
})
function retryPickers() {
	props.pickers?.reload?.()
}
// RB-33: what describes the value's control: the caller's note first (a typed value the server would refuse), then whether it
// is required, what it accepts, its help, the picker's note and the destination refusal, each only while it is shown
const describedIds = computed(() =>
	idList(
		props.describedBy,
		reqId,
		acceptsLine.value && acceptsId,
		props.input.help && helpId,
		!isBindable.value && props.input.kind !== "select" && !!props.input.picker && !!note.value && noteId,
		isBindable.value && destinationRow.value && refusalId
	)
)
</script>

<style scoped lang="scss">
.rb-bf {
	min-width: 0;
}
/* the label, then "required" / "optional" and the type as small muted words (a word each, never colour alone) */
.rb-bf-label {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 2px 6px;
	min-width: 0;
	.rb-bf-name {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.rb-bf-req,
	.rb-bf-chip {
		font-size: 11px;
		color: var(--rb-fg-3);
		overflow-wrap: anywhere;
	}
	.rb-bf-req {
		text-transform: lowercase;
	}
	.rb-bf-chip::before {
		content: "· ";
	}
	/* the small button at the label's end keeps its 22px target without making this row taller than a plain label's */
	.rb-bf-toggle {
		margin: -4px 0 -4px auto;
	}
}
/* a bound value: where it comes from and what it reads, one control */
.rb-bf-summary {
	width: 100%;
	min-width: 0;
	font: inherit;
	text-align: left;
	cursor: pointer;
	&:hover {
		border-color: var(--rb-line);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
	.rb-bf-summary-link {
		flex: none;
		color: var(--rb-ink-primary);
	}
	.rb-bf-summary-chev {
		flex: none;
		color: var(--rb-fg-3);
		transition: transform 0.15s;
	}
	&[aria-expanded="true"] .rb-bf-summary-chev {
		transform: rotate(180deg);
	}
}
.rb-bf-reads {
	flex: 1 1 0;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12px;
	line-height: 1.35;
	code {
		min-width: 0;
		padding: 0;
		background: none;
		font-family: var(--rb-mono);
		font-size: 12px;
		color: var(--rb-fg);
	}
}
/* behind the field: its explanations and the source choice, on a quiet inset */
.rb-bf-more {
	display: flex;
	flex-direction: column;
	gap: 8px;
	min-width: 0;
	padding: 8px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
}
.rb-bf-accepts,
.rb-bf-help {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
.rb-bf-warn {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-ink-warning);
}
.rb-bf-refusal {
	font-weight: 600;
	code {
		font-family: var(--rb-mono);
		overflow-wrap: anywhere;
	}
}
/* the Source switch: the Console's segmented control, wrapping where the pane is narrow */
.rb-bf-source {
	flex-wrap: wrap;
	align-self: flex-start;
	.rbc-seg-opt {
		min-height: 22px;
		padding: 0 6px;
		font-size: 12px;
		&:disabled,
		&[aria-disabled="true"] {
			cursor: not-allowed;
			opacity: 0.45;
		}
	}
}
.rb-bf-retry {
	margin-left: 6px;
	vertical-align: baseline;
}
.rb-bf-empty {
	display: block;
	padding: 6px 10px;
	overflow-wrap: anywhere;
	font-size: 12px;
	color: var(--rb-fg-2);
}
.rb-bf-pick {
	align-self: flex-start;
}
</style>
