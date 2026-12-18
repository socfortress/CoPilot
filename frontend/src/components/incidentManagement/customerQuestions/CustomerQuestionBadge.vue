<template>
	<span
		v-if="count && flag"
		class="question-flag"
		:title="`The customer asked the SOC ${count === 1 ? 'a question' : `${count} questions`} not answered yet`"
		data-testid="customer-question-badge"
	>
		<Icon name="carbon:help" :size="12" />
		{{ count === 1 ? "1 question" : `${count} questions` }}
	</span>
	<Badge
		v-else-if="count"
		type="splitted"
		:size
		bright
		color="warning"
		:title="`The customer asked the SOC ${count === 1 ? 'a question' : `${count} questions`} not answered yet`"
		data-testid="customer-question-badge"
	>
		<template #iconLeft>
			<Icon name="carbon:help" :size="13" />
		</template>
		<template #label>Customer question</template>
		<template #value>{{ count }} open</template>
	</Badge>
</template>

<script setup lang="ts">
import type { QuestionEntity } from "./customerQuestions"
import { computed, onMounted } from "vue"
import Badge from "@/components/common/Badge.vue"
import Icon from "@/components/common/Icon.vue"
import { useOpenCustomerQuestions } from "@/composables/useOpenCustomerQuestions"

/**
 * "Customer question" on a case or alert row while the customer waits for the SOC (#1305): a
 * splitted badge like the row's Status and Assignee, at their size (small in a compact row).
 */
const { entity, entityId, size, flag } = defineProps<{
	entity: QuestionEntity
	entityId: number
	size?: "small" | "medium"
	/** A small outlined flag, for the alert card's top line. */
	flag?: boolean
}>()

const { ensure, countFor } = useOpenCustomerQuestions()
const count = computed(() => countFor(entity, entityId))

onMounted(() => {
	ensure()
})
</script>

<style lang="scss" scoped>
.question-flag {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	height: 18px;
	padding: 0 6px;
	border: 1px solid rgba(var(--warning-color-rgb) / 0.45);
	border-radius: var(--border-radius-small);
	font-family: var(--font-family-mono);
	font-size: 10px;
	letter-spacing: 0.06em;
	text-transform: uppercase;
	color: var(--warning-color);
	white-space: nowrap;
}
</style>
