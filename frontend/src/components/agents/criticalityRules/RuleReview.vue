<template>
	<div class="flex flex-col gap-4" data-testid="rule-review">
		<RuleConditions v-if="subject" :rule="subject" />

		<p class="text-default m-0" data-testid="rule-review-change">{{ changeText(review, rule) }}</p>

		<n-scrollbar v-if="review.groups.length" class="border-default max-h-[45vh] rounded-lg border">
			<dl class="divide-border m-0 divide-y">
				<div
					v-for="(group, index) of review.groups"
					:key="index"
					class="grid grid-cols-1 gap-x-4 gap-y-1 px-4 py-2.5 sm:grid-cols-[1fr_4fr]"
					data-testid="rule-review-group"
				>
					<dt class="text-default text-sm font-normal">{{ agentsText(group.agents) }}</dt>
					<dd class="m-0 flex min-w-0 flex-col gap-0.5 text-sm">
						<span v-if="group.by_hand">Set by hand, so the level stays</span>
						<span v-else class="flex flex-wrap items-center gap-x-1.5">
							<template v-if="group.criticality !== group.new_criticality">
								<CriticalityTag :criticality="group.criticality" size="medium" />
								<span v-if="group.rule && group.rule !== old?.name">by “{{ group.rule }}”</span>
								<span>→</span>
							</template>
							<span v-else>Stays</span>
							<CriticalityTag :criticality="group.new_criticality" size="medium" />
							<span v-if="group.new_rule && group.new_rule !== rule?.name">
								by “{{ group.new_rule }}”
							</span>
						</span>
						<bdi class="text-secondary text-xs break-words">{{ namesText(group) }}</bdi>
					</dd>
				</div>
			</dl>
		</n-scrollbar>

		<p v-if="review.changing" class="text-default m-0" data-testid="rule-review-alerts">{{ alertsText(review) }}</p>
	</div>
</template>

<script setup lang="ts">
// What a change to a criticality rule does (#1434), before it is made: which agents get which level, and
// what that does to their open alerts.
import type { CriticalityRule, RuleBody, RuleReview } from "@/types/criticality-rules"
import { NScrollbar } from "naive-ui"
import { computed } from "vue"
import CriticalityTag from "../assetContext/CriticalityTag.vue"
import { agentsText } from "../bulkEdit/bulkEdit"
import RuleConditions from "./RuleConditions.vue"
import { alertsText, changeText, namesText } from "./rules"

const { old, rule, review } = defineProps<{
	/** The rule as it is; null for a new one. */
	old: CriticalityRule | null
	/** The rule as it would be; null to delete it. */
	rule: RuleBody | null
	review: RuleReview
}>()

const subject = computed(() => rule ?? old)
</script>
