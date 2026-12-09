<template>
	<div class="rb-boolp">
		<div
			class="rb-boolp-seg"
			role="group"
			:aria-labelledby="labelledby || undefined"
			:aria-label="labelledby ? undefined : visibleText(label)"
			:aria-describedby="idList(describedby, stateId)"
		>
			<button type="button" :aria-pressed="view.choice === 'default' ? 'true' : 'false'" @click="choose('default')">
				{{ view.defaultLabel }}
			</button>
			<button type="button" :aria-pressed="view.choice === 'on' ? 'true' : 'false'" @click="choose('on')">On</button>
			<button type="button" :aria-pressed="view.choice === 'off' ? 'true' : 'false'" @click="choose('off')">Off</button>
		</div>
		<div :id="stateId" class="rb-boolp-state" :class="{ on: view.on, custom: view.custom !== null }">{{ visibleText(view.stateText) }}</div>
	</div>
</template>

<script setup lang="ts">
// D32: a bool artifact / action parameter as three choices: Default (leaves the parameter unset, so the artifact's
// own default applies, and says which it is), On and Off. The state line under it says what the collection runs
// with, so an unset parameter defaulting to Y never reads Off. All logic is boolParam.ts; this only renders it.
import type { BoolChoice } from "./boolParam"
import { computed, useId } from "vue"
import { BOOL_CHOICE_VALUE, boolParamView } from "./boolParam"
import { idList } from "./selectLabel"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	/** The parameter's current value, as `paramValue` reads it ('' when unset). */
	value: string
	/** The artifact's declared default (Velociraptor's 'Y', 'N', true...). */
	defaultValue?: unknown
	/** The parameter's label, for the group's accessible name. */
	label: string
	/** RB-33: the ids of the row's visible name ("Parameter" + its label), which name the group in place of `label`. */
	labelledby?: string
	/** RB-33: the ids of the row's description, default and error, read with the group before what it runs with. */
	describedby?: string
}>()
const emit = defineEmits<{ (e: "update:value", value: string): void }>()

// RB-33: the state line ("runs with On") describes the group, after the row's own text
const stateId = `rb-boolp-state-${useId()}`
const view = computed(() => boolParamView(props.value, props.defaultValue))

function choose(choice: BoolChoice) {
	emit("update:value", BOOL_CHOICE_VALUE[choice])
}
</script>

<style scoped lang="scss">
.rb-boolp {
	display: flex;
	flex-direction: column;
	gap: 4px;
}
.rb-boolp-seg {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: center;
	align-self: flex-start;
	gap: 2px;
	padding: 2px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-sunken);
	button {
		padding: 2px 10px;
		border: none;
		border-radius: 5px;
		background: transparent;
		color: var(--rb-fg-2);
		font-size: 12px;
		font-weight: 600;
		cursor: pointer;
		overflow-wrap: anywhere;
		&[aria-pressed="true"] {
			background: var(--rb-surface);
			color: var(--rb-fg);
			box-shadow: var(--rb-card-shadow);
		}
		&:hover:not([aria-pressed="true"]):not(:disabled):not([aria-disabled="true"]) {
			color: var(--rb-fg);
			background: var(--rb-hover);
		}
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 1px;
		}
	}
}
.rb-boolp-state {
	font-size: 11.5px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	&.on {
		color: var(--rb-ink-success);
		font-weight: 600;
	}
	&.custom {
		color: var(--rb-ink-warning);
	}
}
</style>
