<template>
	<!-- Labelled facts in one hairline grid: two columns from `sm`, a fingerprint or an orphan across both. -->
	<dl class="bg-border border-default m-0 grid grid-cols-1 gap-px overflow-hidden rounded-lg border sm:grid-cols-2">
		<div
			v-for="(fact, index) of facts"
			:key="fact.key"
			class="bg-default flex min-w-0 flex-col gap-0.5 px-3 py-2"
			:class="wide[index] ? 'sm:col-span-2' : ''"
			:data-testid="`attack-surface-fact-${fact.key}`"
		>
			<dt class="text-tertiary text-2xs font-medium tracking-[0.12em] uppercase">{{ fact.label }}</dt>
			<dd class="text-default m-0" :class="fact.mono ? 'font-mono text-xs break-all' : 'text-sm break-words'">
				<AttackSurfaceSegments :segments="fact.segments" />
			</dd>
		</div>
	</dl>
</template>

<script setup lang="ts">
import type { Fact } from "./serviceFacts"
import { computed } from "vue"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"

const { facts } = defineProps<{ facts: Fact[] }>()

/** Which cells take both columns: a fingerprint always, and a cell left alone on its row, so no gap shows. */
const wide = computed(() => {
	const spans = facts.map(fact => Boolean(fact.mono))
	let column = 0
	spans.forEach((span, index) => {
		if (span) {
			if (column === 1) spans[index - 1] = true
			column = 0
		} else {
			column = (column + 1) % 2
		}
	})
	if (column === 1) spans[spans.length - 1] = true
	return spans
})
</script>
