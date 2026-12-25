<template>
	<span
		class="inline-flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1 text-xs"
		data-testid="attack-surface-vulnerable"
	>
		<template v-if="service.vulnerable === 'listed'">
			<AttackSurfaceSeverityTags :counts="service.vulnerabilities" of="vulnerabilities" :room="2" />
			<span v-if="service.epss !== null" class="text-secondary" :title="`The highest of them. ${EPSS_HINT}`">
				EPSS {{ epssText(service.epss) }}
			</span>
			<span v-if="missing" class="text-tertiary" :title="`Not known: ${missing}`">Rest not known</span>
		</template>
		<span v-else-if="service.vulnerable === 'none'" class="text-secondary">None listed</span>
		<template v-else-if="service.vulnerable === 'unknown'">
			<span class="text-secondary">Not known</span>
			<span class="text-tertiary">{{ missing }}</span>
		</template>
	</span>
</template>

<script setup lang="ts">
// What Wazuh lists in the software behind a port, in a row's room (#1468): how much of the worst, that there is nothing,
// or why that isn't known. For a port with an agent that counts.
import type { AttackSurfaceService } from "@/types/attack-surface"
import { computed } from "vue"
import AttackSurfaceSeverityTags from "./AttackSurfaceSeverityTags.vue"
import { EPSS_HINT, epssText, unknownText } from "./software"

const { service } = defineProps<{
	service: Pick<AttackSurfaceService, "vulnerable" | "vulnerabilities" | "epss" | "agents">
}>()

const missing = computed(() => unknownText(service.agents))
</script>
