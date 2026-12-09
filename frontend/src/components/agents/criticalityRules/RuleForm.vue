<template>
	<div class="flex flex-col gap-4" data-testid="rule-form">
		<div class="grid grid-cols-1 gap-x-4 gap-y-4 sm:grid-cols-[2fr_1fr]">
			<n-form-item
				label="Name"
				:feedback="problems.name"
				:validation-status="problems.name ? 'error' : undefined"
				:show-feedback="!!problems.name"
			>
				<n-input
					v-model:value="draft.name"
					:maxlength="RULE_NAME_MAX"
					placeholder="Shown on the agents it sets"
					data-testid="rule-name"
				/>
			</n-form-item>
			<n-form-item label="Criticality" :show-feedback="false">
				<n-select
					v-model:value="draft.level"
					:options="LEVELS"
					:render-label="renderCriticality"
					placeholder="Choose a level"
					data-testid="rule-level"
				/>
			</n-form-item>
		</div>

		<n-form-item
			label="Agents with any of these tags"
			:feedback="problems.tags ?? TAGS_HINT"
			:validation-status="problems.tags ? 'error' : undefined"
		>
			<n-select
				v-model:value="draft.tags"
				:options="tagOptions"
				placeholder="label or key=value, then Enter"
				multiple
				filterable
				tag
				clearable
				data-testid="rule-tags"
			/>
		</n-form-item>

		<n-form-item label="Customers" :show-feedback="false">
			<div class="grid w-full grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-[1fr_2fr]">
				<n-select v-model:value="draft.customer_scope" :options="CUSTOMER_SCOPES" data-testid="rule-scope" />
				<n-select
					v-if="draft.customer_scope !== 'all'"
					v-model:value="draft.customer_codes"
					:options="customers"
					:loading="loadingCustomers"
					placeholder="Choose customers"
					multiple
					filterable
					clearable
					data-testid="rule-customers"
				/>
			</div>
		</n-form-item>

		<div v-for="{ key, label, hint } of TOGGLES" :key class="flex items-center gap-3">
			<n-switch v-model:value="draft[key]" :aria-labelledby="`rule-${key}`" :data-testid="`rule-${key}`" />
			<span class="flex flex-col">
				<span :id="`rule-${key}`" class="text-default text-sm">{{ label }}</span>
				<span class="text-secondary text-xs">{{ hint }}</span>
			</span>
		</div>
	</div>
</template>

<script setup lang="ts">
// The fields of a criticality rule (#1434).
import type { SelectOption } from "naive-ui"
import type { RuleDraft } from "./rules"
import { NFormItem, NInput, NSelect, NSwitch } from "naive-ui"
import { computed, onBeforeMount } from "vue"
import { useCustomerOptions } from "@/composables/useCustomerOptions"
import { CRITICALITY_FILTER_OPTIONS, NOT_SET } from "../assetContext/criticality"
import { renderCriticality } from "../assetContext/renderCriticality"
import { CUSTOMER_SCOPES, draftProblems, RULE_NAME_MAX } from "./rules"

const { tagOptions } = defineProps<{ tagOptions: SelectOption[] }>()

const draft = defineModel<RuleDraft>("draft", { required: true })

const LEVELS = CRITICALITY_FILTER_OPTIONS.filter(option => option.value !== NOT_SET)

const TAGS_HINT =
	"Automatic tags and tags people add both count. “database” covers every database, “database=PostgreSQL” only that one."

const TOGGLES = [
	{
		key: "servers_only",
		label: "Servers only",
		hint: "Windows Server and Linux count as servers. Windows 10, Windows 11 and macOS don't."
	},
	{
		key: "listening_only",
		label: "Only software that listens on the network",
		hint: "Leaves out software only its own machine can reach. Tags people add always count."
	},
	{ key: "enabled", label: "Switched on", hint: "You see what it changes before it's saved." }
] as const

const { options: customers, loading: loadingCustomers, load: loadCustomers } = useCustomerOptions()
const problems = computed(() => draftProblems(draft.value))

onBeforeMount(loadCustomers)
</script>
