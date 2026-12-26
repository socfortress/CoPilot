<template>
	<!-- What the scan saw that makes the exposure: the names are CoPilot's, the values what the host sent. -->
	<!-- On a phone a long name wraps too, and a value breaks between its words before it breaks inside one. -->
	<dl
		class="border-default m-0 grid grid-cols-[fit-content(45%)_minmax(0,1fr)] gap-x-4 gap-y-1 rounded-md border px-3 py-2 text-xs"
		data-testid="attack-surface-evidence"
	>
		<template v-for="entry of entries" :key="entry.key">
			<dt class="text-tertiary">{{ entry.label }}</dt>
			<dd class="text-default m-0 font-mono wrap-anywhere"><AttackSurfaceText :text="entry.value" /></dd>
		</template>
	</dl>
</template>

<script setup lang="ts">
import { computed } from "vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { evidenceEntries } from "./evidence"

const { evidence } = defineProps<{ evidence: Record<string, unknown> }>()

const entries = computed(() => evidenceEntries(evidence))
</script>
