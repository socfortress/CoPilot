<template>
	<section class="flex flex-col gap-2" data-testid="attack-surface-software">
		<div class="flex min-h-6 flex-wrap items-center gap-x-3 gap-y-1">
			<span :class="SECTION_LABEL">Vulnerabilities</span>
			<span v-if="order" class="text-tertiary text-xs">{{ order }}</span>
			<AttackSurfaceSeverityTags
				v-if="service.vulnerable === 'listed' && behind.length > 1"
				class="sm:ml-auto"
				:counts="service.vulnerabilities"
				of="vulnerabilities"
			/>
		</div>
		<p v-if="!behind.length" class="text-secondary m-0 text-sm" data-testid="attack-surface-software-suggested">
			Once someone confirms which agent answers, this says what Wazuh lists in its software.
		</p>
		<p v-if="!service.has_kev" class="text-secondary m-0 text-sm" data-testid="attack-surface-software-kev">
			{{ NO_KEV }}
		</p>
		<p v-if="windows" class="text-secondary m-0 text-sm" data-testid="attack-surface-software-windows">
			<AttackSurfaceSegments :segments="windows" />
		</p>
		<AttackSurfaceSoftwareCard
			v-for="one of behind"
			:key="`${agentKey(one.agent)} ${one.software?.id ?? ''}`"
			:software="one.software"
			:on="one.agent"
			:named="severalAgents"
			:customer-code="service.customer_code"
		/>
	</section>
</template>

<script setup lang="ts">
// The software that answers on a port, and what Wazuh lists as vulnerable in it (#1468). For a port that has agents:
// only one that counts has software.
import type { AttackSurfaceServiceDetail } from "@/types/attack-surface"
import { computed } from "vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { agentKey } from "./agents"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceSeverityTags from "./AttackSurfaceSeverityTags.vue"
import AttackSurfaceSoftwareCard from "./AttackSurfaceSoftwareCard.vue"
import { byUrgency, NO_KEV, windowsSegments } from "./software"

const { service } = defineProps<{ service: AttackSurfaceServiceDetail }>()

const counting = computed(() => service.agents.filter(match => match.state === "matched"))
const severalAgents = computed(() => counting.value.length > 1)
const software = computed(() => counting.value.flatMap(match => match.software))
const windows = computed(() => windowsSegments(software.value))
/** How the vulnerabilities are sorted. Without EPSS scores CoPilot can't say which are likeliest. */
const order = computed(() => {
	const listed = software.value.flatMap(one => one.listed ?? [])
	if (!listed.length) return ""
	const scored = listed.some(one => one.epss !== null)
	if (listed.some(one => one.kev)) {
		return `Those known to be exploited first, then the ${scored ? "likeliest to be" : "worst"}`
	}
	return scored ? "The likeliest to be exploited first" : "The worst first"
})
/** Each agent with each piece of its software, or without any while CoPilot hasn't looked yet. */
const behind = computed(() =>
	counting.value
		.flatMap(({ agent, software }) => (software.length ? software : [null]).map(one => ({ agent, software: one })))
		.sort((a, b) => byUrgency(a.software, b.software))
)
</script>
