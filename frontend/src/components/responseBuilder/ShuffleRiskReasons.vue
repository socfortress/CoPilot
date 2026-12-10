<template>
	<div v-if="reasons.length" class="rb-risk-reasons" :class="{ dense, headless }" data-test="shuffle-risk-reasons">
		<div v-if="!headless" class="rb-risk-reasons-head">
			<Icon name="carbon:locked" :size="12" />
			{{ RISK_REASONS_HEAD }}
		</div>
		<ul class="rb-risk-reasons-list">
			<li v-for="(r, i) in reasons" :key="i">{{ visibleText(r) }}</li>
		</ul>
	</div>
</template>

<script setup lang="ts">
// SB-15: why a Shuffle workflow's risk needs approval (`risk_reasons`, each line the server's text), so a reason such as
// the User Input trigger one explains the "Needs approval" badge before the workflow is placed or run.
// Every line is untrusted plain text: mustache through visibleText, never markup, never cut.
import Icon from "@/components/common/Icon.vue"
import { RISK_REASONS_HEAD } from "./shuffleWaiting"
import { visibleText } from "./untrustedText"

// headless: the caller already titles the list (ActionDoc's own h3), so it isn't said twice
withDefaults(defineProps<{ reasons: readonly string[]; dense?: boolean; headless?: boolean }>(), { dense: false, headless: false })
</script>

<style scoped lang="scss">
.rb-risk-reasons {
	margin: 8px 0 0;
	min-width: 0;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	.rb-risk-reasons-head {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-weight: 600;
		color: var(--rb-ink-warning);
	}
	.rb-risk-reasons-list {
		margin: 3px 0 0;
		padding: 0 0 0 18px;
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	&.headless .rb-risk-reasons-list { margin-top: 0; }
	&.dense {
		margin-top: 4px;
		font-size: 11px;
	}
}
</style>
