<template>
	<UbaSection title="Score at opening" test-id="uba-opening-score">
		<dl class="m-0 flex flex-wrap gap-x-8 gap-y-2">
			<div>
				<dt class="text-secondary text-xs">Prior risk</dt>
				<dd class="m-0 font-mono font-semibold tabular-nums">{{ points.format(score.prior_risk) }}</dd>
			</div>
			<div>
				<dt class="text-secondary text-xs">Added by this event</dt>
				<dd class="m-0 font-mono font-semibold tabular-nums">{{ points.format(score.added_points) }}</dd>
			</div>
			<div>
				<dt class="text-secondary text-xs">Risk at opening</dt>
				<dd class="m-0 font-mono font-semibold tabular-nums">{{ points.format(score.opening_risk) }}</dd>
			</div>
		</dl>
		<p class="text-secondary m-0 text-xs">
			Opening rule
			<code>{{ score.trigger_rule_id }}</code>
		</p>
		<div v-if="score.top_contributors.length">
			<h4 class="text-default m-0 mb-1 text-xs font-semibold">Top earlier contributors at opening</h4>
			<ul class="m-0 list-none p-0">
				<li
					v-for="contributor in score.top_contributors"
					:key="contributor.rule_id"
					class="border-default flex flex-wrap items-start gap-x-4 gap-y-1 border-t py-1.5 text-xs"
				>
					<code class="min-w-0 flex-1 break-all">{{ contributor.rule_id }}</code>
					<span class="font-mono tabular-nums">{{ points.format(contributor.points) }} pts</span>
					<UbaEvidence
						v-if="contributor.evidence.length"
						:key="JSON.stringify([customerCode, alertId, contributor.rule_id])"
						:customer-code
						:target="{ alertId, ruleId: contributor.rule_id }"
						:count="contributor.evidence.length"
					/>
				</li>
			</ul>
		</div>
	</UbaSection>
</template>

<script setup lang="ts">
import type { UbaOpeningScore } from "@/types/uba"
import UbaEvidence from "./UbaEvidence.vue"
import UbaSection from "./ui/UbaSection.vue"

const { score, alertId, customerCode } = defineProps<{
	score: UbaOpeningScore
	alertId: string
	customerCode: string
}>()
// Small effective contributions and an actual zero have different meanings in triage.
const points = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 6 })
</script>
