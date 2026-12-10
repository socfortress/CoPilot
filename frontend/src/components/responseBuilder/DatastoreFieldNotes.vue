<template>
	<div v-if="shown" class="rb-ds-notes" :data-test="`ds-notes-${inputName}`">
		<p v-for="(h, i) in notes.help" :key="`h${i}`" class="rb-ds-help">{{ visibleText(h) }}</p>
		<p v-if="notes.boundNote" class="rb-ds-help" data-test="ds-bound">{{ notes.boundNote }}</p>
		<!-- the count changes on every keystroke, so it is plain text; only crossing the limit is announced -->
		<span v-if="notes.counter" class="rb-ds-counter" :class="{ over: notes.counter.over }" data-test="ds-counter">{{ notes.counter.text }}</span>
		<span v-if="notes.counter" class="rb-ds-sr" role="status" aria-live="polite" data-test="ds-counter-live">{{ overText }}</span>
		<p v-for="(w, i) in notes.warnings" :key="`w${i}`" class="rb-ds-warn" data-test="ds-warning">
			<Icon name="carbon:warning-alt" :size="12" />
			<span>{{ visibleText(w) }}</span>
		</p>
	</div>
</template>

<script setup lang="ts">
// SB-5: what the inspector says under one input of a Shuffle datastore block (shuffleDatastore.ts datastoreFieldNotes):
// what the server would refuse in a typed value (advisory: its fixed issues are the ones that count; each rule itself is
// the server's help, shown by BindingField), and a UTF-8 byte counter against 64 KB for a typed value. SB-9: while the
// block loops, a read listing its category and a block reading no item say what the server would refuse. Plain props, every text through
// mustache; nothing is cut.
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { datastoreFieldNotes, OVER_LIMIT_TEXT } from "./shuffleDatastore"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	nodeType: string
	inputName: string
	bindings: Readonly<Record<string, unknown>>
	/** SB-9: the block's for-each (set while it loops over a list): adds the server's two for-each refusals ahead of Validate. */
	foreach?: unknown
}>()

const notes = computed(() => datastoreFieldNotes(props.nodeType, props.inputName, props.bindings, props.foreach))
// what the live region says: only whether the value is over the limit, so a screen reader hears it once per crossing
const overText = computed(() => (notes.value.counter?.over ? OVER_LIMIT_TEXT : ""))
const shown = computed(() => notes.value.help.length > 0 || notes.value.warnings.length > 0 || !!notes.value.counter || !!notes.value.boundNote)
</script>

<style scoped lang="scss">
.rb-ds-notes {
	display: flex;
	flex-direction: column;
	gap: 3px;
	min-width: 0;
	margin: -6px 0 12px;
	font-size: 11.5px;
	line-height: 1.45;
	overflow-wrap: anywhere;
}
.rb-ds-help {
	margin: 0;
	min-width: 0;
	color: var(--rb-fg-2);
}
.rb-ds-counter {
	align-self: flex-start;
	padding: 0 6px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-sunken);
	font-size: 11px;
	font-weight: 600;
	font-variant-numeric: tabular-nums;
	color: var(--rb-fg-2);
	&.over {
		border-color: var(--error-color);
		color: var(--rb-ink-error);
	}
}
.rb-ds-sr {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	padding: 0;
	border: 0;
	overflow: hidden; /* rb-clip: sr-only, hides no readable text (its one short sentence is announced, never shown) */
	clip: rect(0, 0, 0, 0);
}
.rb-ds-warn {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	margin: 0;
	min-width: 0;
	color: var(--rb-ink-warning);
	> :first-child {
		flex-shrink: 0;
		margin-top: 2px;
	}
}
</style>
