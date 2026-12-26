<template>
	<div class="rb-bf">
		<div class="rb-bf-label">
			<!-- RB-33: the row word (an argument's "Argument", a Format slot's "Slot 1") read before the label, never shown -->
			<span v-if="prefixText" :id="prefixId" hidden>{{ prefixText }}</span>
			<span :id="nameId" class="rb-bf-name">{{ visibleText(input.label || input.name) }}</span>
			<span :id="reqId" class="rb-bf-req" :class="{ required: input.required }">{{ input.required ? "Required" : "Optional" }}</span>
			<span class="rb-bf-chip" :title="kindOf(input)">{{ typeChip }}</span>
		</div>
		<div v-if="acceptsLine" :id="acceptsId" class="rb-bf-accepts">Accepts: {{ visibleText(acceptsLine) }}</div>
		<div v-if="input.help" :id="helpId" class="rb-bf-help">{{ visibleText(input.help) }}</div>

		<!-- a bindable input (an entity, or a free-text value): choose where the value comes from -->
		<template v-if="isBindable">
			<!-- RB-33: each input's switch is named by its own label ("<label> value source") -->
			<span :id="sourceWordId" hidden>{{ VALUE_SOURCE_WORD }}</span>
			<div class="rb-bf-source" role="group" :aria-labelledby="idList(labelledBy, sourceWordId)">
				<!-- SB-5: a source closed by the datastore rule stays focusable (aria-disabled), its reason on screen below -->
				<button
					v-for="s in SOURCES"
					:key="s.value"
					type="button"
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
				<button :id="pickBtnId" type="button" class="rb-bf-pick" :aria-labelledby="idList(pickBtnId, labelledBy)" @click="datapathPickerOpen = true">
					<Icon name="carbon:data-view-alt" :size="12" />
					{{ nodeRefPath(node, input.name) ? "Change datapath" : "Choose a datapath" }}
				</button>
				<DatapathPicker v-if="datapathPickerOpen" :node :input :name-prefix="prefixText" @close="datapathPickerOpen = false" />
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

			<!-- Value: a typed literal -->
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

			<div v-if="source !== 'literal'" class="rb-bf-reads">
				reads: <code><Breakable :text="readsText" mono /></code>
			</div>
			<!-- RB-17D: fetched data where the chosen Shuffle action sends the request (or who receives it): the run refuses
			     it, said while building in the engine's own words; the origin block's name is untrusted text -->
			<div v-if="destinationRow" :id="refusalId" class="rb-bf-warn rb-bf-refusal" role="alert" data-test="bf-destination-refusal">
				{{ DESTINATION_UNTRUSTED_WHY }} {{ destinationRefusalText(destinationRow.input) }} From
				<code>{{ visibleText(destinationRow.origin.name) }}</code>.
			</div>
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
				<button v-if="note.retry" type="button" class="rb-bf-pick rb-bf-retry" data-test="bf-picker-retry" @click="retryPickers">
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
	</div>
</template>

<script setup lang="ts">
// One full-width, self-explaining input editor (D15): label, Required/Optional, a type chip, what it
// accepts, its help and default, and a Source control (Run input | Block output | Current item | Value)
// for an entity input. Pick lists (event source, assignee, alert tag) are fed from GET /pickers through
// the parent. Nothing is cut: help and values wrap, the Value editor is an autosize textarea. Reuses the
// builder context's binding writers so useBuilder.ts stays untouched.
import type { Pickers } from "./pickerNotes"
import type { PlaybookNodeInputDef } from "@/types/playbooks.d"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { NInput, NSelect } from "naive-ui"
import { computed, ref, useId } from "vue"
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
function defaultEntity(): string {
	const want = props.input.entity_type
	if (want && ENTITY_TYPES.some(e => e.key === want)) return want
	return ENTITY_TYPES[0]?.key ?? "ip"
}
function pickSource(s: Source) {
	if (!sourceEnabled(s)) return
	if (s === source.value) return
	if (s === "entity") {
		onBindSelect(props.node, props.input.name, defaultEntity())
	} else if (s === "node") {
		// #1473: the nearest block above (bindingOptions lists them nearest first), and straight on to its fields: left
		// at the block alone, the input read the whole block, and a Format wrote its JSON ({"ioc":…}) into a comment.
		onBindSelect(props.node, props.input.name, nodeOptions.value[0]?.value ?? "__literal__")
		if (nodeOptions.value.length) datapathPickerOpen.value = true
	} else if (s === "item") {
		onBindSelect(props.node, props.input.name, ITEM_BINDING)
	} else {
		onBindSelect(props.node, props.input.name, "__literal__")
	}
}
// CF-8: an optional binding also says what it reads when its block didn't run, whole
const readsText = computed(() => {
	const b = props.node.data.bindings[props.input.name]
	const view = bindingText(b, nodeLabels.value, entities)
	if (!isOptionalRef(b)) return view.text
	return `${view.text} · if not run: ${view.fallback || "(empty text)"}`
})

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
	display: flex;
	flex-direction: column;
	gap: 4px;
	min-width: 0;
	margin-bottom: 12px;
	padding-bottom: 10px;
	border-bottom: 1px solid var(--rb-line);
}
.rb-bf-label {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 6px;
	min-width: 0;
	.rb-bf-name {
		min-width: 0;
		overflow-wrap: anywhere;
		font-size: 12.5px;
		font-weight: 700;
		color: var(--rb-fg);
	}
	.rb-bf-req {
		font-size: 11px;
		font-weight: 600;
		color: var(--rb-fg-2);
		&.required {
			color: var(--rb-ink-error);
		}
	}
	.rb-bf-chip {
		padding: 0 6px;
		border: 1px solid var(--rb-line);
		border-radius: 999px;
		background: var(--rb-sunken);
		font-size: 11px;
		font-weight: 600;
		color: var(--rb-fg-2);
		overflow-wrap: anywhere;
	}
}
.rb-bf-accepts,
.rb-bf-help {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
.rb-bf-warn {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11.5px;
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
.rb-bf-source {
	display: inline-flex;
	flex-wrap: wrap;
	gap: 2px;
	padding: 2px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-sunken);
	button {
		padding: 2px 9px;
		border: none;
		border-radius: 5px;
		background: transparent;
		color: var(--rb-fg-2);
		font-size: 12px;
		font-weight: 600;
		cursor: pointer;
		&[aria-pressed="true"] {
			background: var(--rb-surface);
			color: var(--rb-fg);
			box-shadow: var(--rb-card-shadow);
		}
		&:hover:not([aria-pressed="true"]):not(:disabled):not([aria-disabled="true"]) {
			color: var(--rb-fg);
			background: var(--rb-hover);
		}
		&:disabled,
		&[aria-disabled="true"] {
			cursor: not-allowed;
			opacity: 0.5;
		}
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 1px;
		}
	}
}
.rb-bf-retry {
	margin-left: 6px;
	padding: 1px 8px;
	vertical-align: baseline;
	font-size: 11.5px;
}
.rb-bf-empty {
	display: block;
	padding: 6px 10px;
	overflow-wrap: anywhere;
	font-size: 12px;
	color: var(--rb-fg-2);
}
.rb-bf-mt {
	margin-top: 5px;
}
.rb-bf-pick {
	display: inline-flex;
	align-items: center;
	align-self: flex-start;
	gap: 5px;
	padding: 4px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-sunken);
	color: var(--rb-ink-primary);
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	&:hover {
		background: var(--rb-hover);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-bf-reads {
	display: flex;
	flex-wrap: wrap;
	align-items: flex-start;
	gap: 3px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	color: var(--rb-fg-2);
	code {
		min-width: 0;
		font-family: var(--rb-mono);
		color: var(--rb-ink-primary);
	}
}
</style>
