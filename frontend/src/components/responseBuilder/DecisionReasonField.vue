<template>
	<div class="rb-reason" data-test="decision-reason-field">
		<div class="rb-reason-lines" data-test="decision-reason-lines">{{ lines }}</div>
		<label class="rb-reason-label" :for="inputId">Reason (optional)</label>
		<NInput
			type="textarea"
			:value="modelValue"
			:autosize="{ minRows: 2, maxRows: 6 }"
			:status="check.ok ? undefined : 'error'"
			:input-props="{ 'id': inputId, 'aria-describedby': hintId }"
			placeholder="Why, in a few words"
			@update:value="emit('update:modelValue', $event)"
		/>
		<div :id="hintId" class="rb-reason-foot">
			<span class="rb-reason-hint">{{ hint }}</span>
			<span class="rb-reason-count" :class="{ over: check.count > max }" data-test="decision-reason-count">{{ check.count }} / {{ max }}</span>
		</div>
		<p v-if="!check.ok" class="rb-reason-error" role="alert" data-test="decision-reason-error">{{ check.message }}</p>
	</div>
</template>

<script setup lang="ts">
// RB-10D: the body of a Deny or Withdraw confirm: the record lines (the action, its target and the customer, already
// shown as text by the caller), then an optional reason. The count is in code points, as the server counts; the server's
// own refusal text shows as soon as the reason would be refused (`checkDecisionReason`, the mirror of the backend's
// `clean_decision_reason`). Everything is bound as text; nothing is truncated.
import { NInput } from "naive-ui"
import { computed, useId } from "vue"
import { checkDecisionReason } from "./decisionReason"

const props = defineProps<{
	lines: string
	max: number
	kind: "deny" | "withdraw"
	modelValue: string
}>()

const emit = defineEmits<{ "update:modelValue": [value: string] }>()

const uid = useId()
const inputId = `rb-reason-${uid}`
const hintId = `rb-reason-hint-${uid}`

const check = computed(() => checkDecisionReason(props.modelValue, props.max))
const hint = computed(() =>
	props.kind === "deny"
		? "The launcher sees it as written; it is kept with the decision and in the audit log."
		: "Kept with the run and in the audit log."
)
</script>

<style scoped lang="scss">
.rb-reason {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
}
.rb-reason-lines {
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	margin-bottom: 4px;
}
.rb-reason-label {
	font-size: 12.5px;
	font-weight: 700;
}
.rb-reason-foot {
	display: flex;
	flex-wrap: wrap;
	justify-content: space-between;
	gap: 4px 12px;
	font-size: 12px;
	color: var(--fg-secondary-color);
}
.rb-reason-hint {
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-reason-count {
	font-variant-numeric: tabular-nums;
	&.over {
		color: var(--error-color);
		font-weight: 700;
	}
}
.rb-reason-error {
	margin: 0;
	font-size: 12px;
	color: var(--error-color);
	overflow-wrap: anywhere;
}
</style>
