<template>
	<!-- The word in the text colour, the icon in the state's: readable in both themes, and never colour alone.
	     As tall as the buttons beside it, so the two line up. -->
	<span
		class="inline-flex h-7 items-center gap-1.5 text-sm font-medium"
		:data-state="state"
		data-testid="connector-state"
	>
		<Icon :name="meta.icon" :size="16" :class="ICON_CLASS[state]" />
		<span>{{ meta.label }}</span>
	</span>
</template>

<script setup lang="ts">
import type { ConnectorState } from "./catalog"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { CONNECTOR_STATES } from "./catalog"

const { state } = defineProps<{ state: ConnectorState }>()

const ICON_CLASS: Record<ConnectorState, string> = {
	verified: "text-success",
	"not-verified": "text-warning",
	"not-set-up": "text-secondary"
}

const meta = computed(() => CONNECTOR_STATES[state])
</script>
