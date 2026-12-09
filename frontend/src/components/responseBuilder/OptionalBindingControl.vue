<template>
	<div v-if="state.show || state.stray" class="rb-ob" data-test="optional-binding-root">
		<div v-if="heading" class="rb-ob-heading">{{ heading }}</div>
		<template v-if="state.show">
			<div class="rb-ob-row" data-test="optional-binding">
				<n-switch
					size="small"
					:value="state.on"
					:disabled="state.disabled"
					:aria-label="`${OPTIONAL_SWITCH_LABEL}: ${rowName}`"
					data-test="optional-switch"
					@update:value="onToggle"
				/>
				<span class="rb-ob-label">{{ OPTIONAL_SWITCH_LABEL }}</span>
			</div>
			<div class="rb-ob-help">{{ OPTIONAL_HELP }}</div>
			<div v-if="state.reason" class="rb-ob-note" data-test="optional-reason">{{ state.reason }}</div>
			<template v-if="state.on">
				<label class="rb-ob-field">
					<span class="rb-ob-field-label">{{ DEFAULT_FIELD_LABEL }}</span>
					<n-input
						size="small"
						type="text"
						:value="text"
						:allow-input
						placeholder="empty text"
						:input-props="{ 'aria-label': `${DEFAULT_FIELD_LABEL} ${rowName}`, 'aria-describedby': defaultDescribedBy }"
						data-test="optional-default"
						@update:value="onDefault"
					/>
				</label>
				<div :id="countId" class="rb-ob-count" data-test="optional-count">{{ codePoints(text).toLocaleString("en-US") }} / {{ max.toLocaleString("en-US") }}</div>
				<div v-if="refused" :id="refusedId" class="rb-ob-warn" role="status" data-test="optional-refused">{{ refused }}</div>
				<div v-if="problem" :id="problemId" class="rb-ob-warn" data-test="optional-problem">{{ problem }}</div>
			</template>
		</template>
		<div v-if="state.stray" class="rb-ob-stray">
			<div class="rb-ob-warn" data-test="optional-stray">{{ state.strayText }}</div>
			<button type="button" class="rb-ob-clear" data-test="optional-clear" @click="onClear">Clear optional settings</button>
		</div>
	</div>
</template>

<script setup lang="ts">
// CF-8: the Optional switch of one block-output binding, and its "If it didn't run:" default. Shown only where the
// server allows it (`optional_allowed`: never a change block, a choice or a Prompt's question / options) and only for
// a block-output binding. Disabled, with the server's own fixed text, on block_status / block_error (optional changes
// nothing there) and on a block that feeds a change action (a default must never reach one). A binding turned off
// loses both keys, so its saved JSON is the old graph's. The default is stored exactly as typed and counted in code
// points, as the server counts it; every text is bound as text. The field refuses an edit that would make the default
// longer than the limit or add an unsafe character, and says so (a paste never vanishes silently); an edit that only
// shortens a stored over-long or unsafe default (an import) is always taken, so it can be fixed by typing.
import type { PlaybookNodeInputDef } from "@/types/playbooks.d"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { NInput, NSwitch } from "naive-ui"
import { computed, ref, useId, watch } from "vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import {
	BINDING_DEFAULT_MAX,
	changeAncestors,
	codePoints,
	defaultProblem,
	defaultText,
	OPTIONAL_HELP,
	OPTIONAL_SWITCH_LABEL,
	OPTIONAL_TEXTS,
	optionalSwitchState,
	refOf,
	refusedInputText,
	unsafeCount
} from "./optionalBindings"
import { idList } from "./selectLabel"
import { visibleText } from "./untrustedText"

const props = withDefaults(
	defineProps<{
		node: FlowNode
		input?: PlaybookNodeInputDef | null
		heading?: string
		/** RB-33: the row word of the input ("Argument", "Slot 1"), read before its label in the switch's and the default's names. */
		namePrefix?: string | null
	}>(),
	{ input: null, heading: "", namePrefix: null }
)

/** The visible label of the default box, also the start of its accessible name. */
const DEFAULT_FIELD_LABEL = "If it didn't run:"
// RB-33: the switch and the default box are named by the row they belong to ("Argument url", "Slot 1 {{1}}"), so two optional
// bindings of one block never read alike; the input's label is untrusted (a catalogue argument name), neutralised as text
const rowName = computed(() => {
	const label = visibleText(props.input?.label || props.input?.name || "")
	return props.namePrefix ? `${props.namePrefix} ${label}` : label
})
const obUid = useId()
const countId = `rb-ob-count-${obUid}`
const refusedId = `rb-ob-refused-${obUid}`
const problemId = `rb-ob-problem-${obUid}`

// Read defensively: the BindingField and DatapathPicker specs mount over stub contexts without these.
const ctx = useBuilderContext()

const feeding = computed(() => changeAncestors(ctx.nodes?.value ?? [], ctx.edges?.value ?? []))
const state = computed(() => optionalSwitchState(props.node, props.input, feeding.value))
const max = computed(() => ctx.cat?.bindingDefaultMax?.value ?? BINDING_DEFAULT_MAX)
const binding = computed(() => (props.input ? props.node.data.bindings[props.input.name] : undefined))
const text = computed(() => defaultText(binding.value))
const problem = computed(() => {
	const ref = refOf(binding.value)
	return ref && ref.optional === true && defaultProblem(ref.default, max.value) ? OPTIONAL_TEXTS.invalid_binding_default : ""
})

/** Why the last edit was refused ('' once an edit is taken or the binding changes). */
const refused = ref("")
watch(binding, () => {
	refused.value = ""
})
/** RB-33: what describes the default box: its count, and why the last edit was refused or what is wrong with it, while shown. */
const defaultDescribedBy = computed(() => idList(countId, !!refused.value && refusedId, !!problem.value && problemId))

/**
 * Takes an edit unless it adds an unsafe character (a tab, a newline, a hidden character) or makes the default
 * longer than the limit; an edit that doesn't add either is always taken, so a stored bad default can be fixed.
 */
function allowInput(value: string): boolean {
	const len = codePoints(value)
	const lengthOk = len <= max.value || len < codePoints(text.value)
	const unsafeOk = unsafeCount(value) <= unsafeCount(text.value)
	refused.value = lengthOk && unsafeOk ? "" : refusedInputText(max.value)
	return lengthOk && unsafeOk
}
function onToggle(on: boolean) {
	if (props.input) ctx.setNodeRefOptional?.(props.node, props.input.name, on)
}
function onDefault(value: string) {
	if (props.input) ctx.setNodeRefDefault?.(props.node, props.input.name, value)
}
function onClear() {
	if (props.input) ctx.clearNodeRefOptional?.(props.node, props.input.name)
}
</script>

<style scoped lang="scss">
.rb-ob {
	display: flex;
	flex-direction: column;
	gap: 4px;
	min-width: 0;
	padding: 6px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-sunken);
}
.rb-ob-heading {
	font-size: 11px;
	font-weight: 700;
	color: var(--rb-fg-2);
}
.rb-ob-row {
	display: flex;
	align-items: center;
	gap: 6px;
}
.rb-ob-label,
.rb-ob-field-label {
	font-size: 12px;
	font-weight: 600;
	color: var(--rb-fg);
}
.rb-ob-help,
.rb-ob-note,
.rb-ob-count {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
.rb-ob-count {
	align-self: flex-end;
	font-family: var(--rb-mono);
}
.rb-ob-field {
	display: flex;
	flex-direction: column;
	gap: 3px;
	min-width: 0;
}
.rb-ob-warn {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-ink-warning);
}
.rb-ob-stray {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	gap: 4px;
}
.rb-ob-clear {
	padding: 2px 9px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-ink-primary);
	font-size: 11.5px;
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
</style>
