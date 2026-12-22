<template>
	<!-- Open exposures by severity, worst first: each a number and a word, never the colour alone. -->
	<span class="inline-flex flex-wrap items-center gap-1" data-testid="attack-surface-severity-tags">
		<span v-if="!entries.length" class="text-tertiary text-xs">{{ none }}</span>
		<n-tag
			v-for="entry of entries"
			:key="entry.severity"
			:type="SEVERITY_TAGS[entry.severity]"
			size="tiny"
			round
			:bordered="false"
			:title="`${entry.count} open at ${SEVERITY_LABELS[entry.severity]} severity`"
		>
			<span class="tabular-nums">{{ entry.count }}</span>
			{{ SEVERITY_LABELS[entry.severity].toLowerCase() }}
		</n-tag>
	</span>
</template>

<script setup lang="ts">
import type { SeverityCounts } from "@/types/attack-surface"
import { NTag } from "naive-ui"
import { computed } from "vue"
import { SEVERITY_LABELS, SEVERITY_TAGS, severityEntries } from "./attackSurface"

const { counts, none = "None open" } = defineProps<{ counts: Partial<SeverityCounts> | null | undefined; none?: string }>()

const entries = computed(() => severityEntries(counts))
</script>
