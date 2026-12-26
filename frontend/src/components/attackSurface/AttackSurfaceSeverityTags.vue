<template>
	<!-- How many there are by severity, worst first: each a number and a word, never the colour alone. -->
	<span class="inline-flex flex-wrap items-center gap-1" data-testid="attack-surface-severity-tags">
		<span v-if="!entries.length" class="text-tertiary text-xs">{{ none }}</span>
		<n-tag
			v-for="entry of entries.slice(0, room)"
			:key="entry.severity"
			:type="SEVERITY_TAGS[entry.severity]"
			size="tiny"
			round
			:bordered="false"
			:title="hint(entry)"
		>
			<span class="tabular-nums">{{ entry.count.toLocaleString() }}</span>
			{{ SEVERITY_LABELS[entry.severity].toLowerCase() }}
		</n-tag>
		<span v-if="rest.count" class="text-tertiary text-xs tabular-nums" :title="rest.text">
			+{{ rest.count.toLocaleString() }}
		</span>
	</span>
</template>

<script setup lang="ts">
import type { Counts } from "./attackSurface"
import type { Severity } from "@/types/attack-surface"
import { NTag } from "naive-ui"
import { computed } from "vue"
import { SEVERITY_LABELS, SEVERITY_TAGS, severityEntries } from "./attackSurface"

const {
	counts,
	none = "None open",
	of = "exposures",
	room = Number.POSITIVE_INFINITY
} = defineProps<{
	counts: Counts
	/** What to say when there are none. */
	none?: string
	/** What is counted. Of ports, each by its worst vulnerability. */
	of?: "exposures" | "vulnerabilities" | "ports"
	/** How many severities to show. The rest are added up. */
	room?: number
}>()

const entries = computed(() => severityEntries(counts))
const rest = computed(() => {
	const left = entries.value.slice(room)
	return {
		count: left.reduce((sum, entry) => sum + entry.count, 0),
		text: left.map(entry => `${entry.count} ${SEVERITY_LABELS[entry.severity].toLowerCase()}`).join(", ")
	}
})

function hint({ severity, count }: { severity: Severity; count: number }): string {
	const label = SEVERITY_LABELS[severity]
	if (of === "exposures") return `${count} open at ${label} severity`
	if (of === "ports") return `${count} open ${count === 1 ? "port" : "ports"}, ${label.toLowerCase()} the worst`
	return `${count} ${count === 1 ? "vulnerability" : "vulnerabilities"}, ${label.toLowerCase()}`
}
</script>
