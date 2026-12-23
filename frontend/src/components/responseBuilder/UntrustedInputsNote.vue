<template>
	<div class="rb-untrusted-note" data-test="untrusted-note">
		<Icon name="carbon:warning-alt-filled" :size="14" />
		<div>
			<strong>{{ title }}</strong>
			{{ lead }}
			<ul>
				<li v-for="u in rows" :key="u.input">
					<code>{{ visibleText(u.input) }}</code> ← from block <code>{{ visibleText(u.source) }}</code>
					<span v-if="u.blockType" class="rb-untrusted-type">({{ visibleText(u.blockType) }})</span>
				</li>
			</ul>
		</div>
	</div>
</template>

<script setup lang="ts">
// RB-9D: the approval card's untrusted-inputs warning (ApprovalCard's .rb-approval-taint), for a card that isn't an
// approval: each input carrying fetched data and the block it came from, every name as text.
import type { UntrustedSourceRow } from "./blockNames"
import Icon from "@/components/common/Icon.vue"
import { visibleText } from "./untrustedText"

defineProps<{ rows: UntrustedSourceRow[]; title: string; lead: string }>()
</script>

<style scoped lang="scss">
.rb-untrusted-note {
	display: flex;
	gap: 7px;
	margin: 0 0 9px;
	padding: 8px 9px;
	border-radius: var(--rb-r);
	border: 1px solid color-mix(in srgb, var(--warning-color) 32%, transparent);
	background: color-mix(in srgb, var(--warning-color) 9%, transparent);
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	min-width: 0;
	overflow-wrap: anywhere;
	> :first-child {
		color: var(--rb-ink-warning);
		flex-shrink: 0;
		margin-top: 1px;
	}
	strong {
		color: var(--rb-fg);
	}
	ul {
		margin: 4px 0 0;
		padding-left: 16px;
	}
	code {
		font-family: var(--rb-mono);
		font-size: 11px;
		padding: 0 3px;
		border-radius: 3px;
		background: color-mix(in srgb, var(--warning-color) 16%, transparent);
	}
}
.rb-untrusted-type {
	color: var(--rb-fg-2);
}
</style>
