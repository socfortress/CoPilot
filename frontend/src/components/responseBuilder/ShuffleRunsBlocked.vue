<template>
	<div class="rb-sh-blocked" :role="live ? 'status' : 'note'" data-test="shuffle-runs-blocked">
		<Icon name="carbon:warning-alt-filled" :size="14" />
		<div class="rb-sh-blocked-text">
			<p class="rb-sh-blocked-reason">{{ visibleText(text) }}</p>
			<p class="rb-sh-blocked-hint">{{ RUNS_BLOCKED_HINT }}</p>
		</div>
	</div>
</template>

<script setup lang="ts">
// SH4: Shuffle is refusing this customer's runs (status `runs_blocked`): said with its reason wherever a Shuffle block
// or the Shuffle app is shown. Placing and configuring blocks stay allowed.
import Icon from "@/components/common/Icon.vue"
import { RUNS_BLOCKED_HINT } from "./shuffle"
import { visibleText } from "./untrustedText"

// Only the one page-level banner (the Configure pane, the Shuffle app page's head) is a live region (`live`): the
// others are notes, so a screen reader isn't told the same warning once per card.
withDefaults(defineProps<{ text: string; live?: boolean }>(), { live: false })
</script>

<style scoped lang="scss">
.rb-sh-blocked {
	display: flex;
	align-items: flex-start;
	gap: 6px;
	margin: 8px 0;
	padding: 8px 10px;
	border: 1px solid var(--warning-color);
	border-radius: 8px;
	background: color-mix(in srgb, var(--warning-color) 7%, transparent);
	color: var(--rb-ink-warning);
	min-width: 0;
	overflow-wrap: anywhere;
	.rb-sh-blocked-text {
		min-width: 0;
	}
	.rb-sh-blocked-reason {
		margin: 0;
		font-size: 12px;
		font-weight: 600;
	}
	.rb-sh-blocked-hint {
		margin: 2px 0 0;
		font-size: 11.5px;
		color: var(--rb-fg-2);
	}
}
</style>
