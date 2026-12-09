<template>
	<span class="rb-ds-hidden" data-test="ds-value-hidden">
		<span class="rb-ds-hidden-tag">
			<Icon name="carbon:view-off" :size="12" />
			<span>{{ VALUE_HIDDEN_TAG }}</span>
		</span>
		<span v-if="sizeText" class="rb-ds-hidden-size" data-test="ds-value-hidden-size">{{ sizeText }}</span>
		<span v-if="!compact" class="rb-ds-hidden-reason" data-test="ds-value-hidden-reason">{{ reasonText }}</span>
	</span>
</template>

<script setup lang="ts">
// SB-10: what a Shuffle datastore value the server hid shows in its place (a read's value, a listed item's, a for-each
// row's, a queued delete's preview): a neutral "Value hidden" tag, its size and the server's reason, all as text. The
// value itself never reaches the browser (the server sends only a marker), so there is nothing to copy here. The reason
// reads without its own leading "Value hidden: ", which the tag already says. `compact` (a table cell): the tag and the
// size only, the reason said once by the table above its rows (and whole in its value_redacted_reason column).
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { DATASTORE_VALUE_HIDDEN, hiddenReasonText, VALUE_HIDDEN_TAG } from "./shuffleDatastore"
import { visibleText } from "./untrustedText"

const props = defineProps<{ reason: string | null; sizeText?: string | null; compact?: boolean }>()

const reasonText = computed(() => visibleText(hiddenReasonText(props.reason ?? DATASTORE_VALUE_HIDDEN)))
</script>

<style scoped lang="scss">
.rb-ds-hidden {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 2px 6px;
	min-width: 0;
	white-space: normal;
	overflow-wrap: anywhere;
	font-family: var(--font-family);
	.rb-ds-hidden-tag {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		padding: 0 6px;
		border: 1px solid var(--rb-line);
		border-radius: 6px;
		background: var(--rb-sunken);
		color: var(--rb-fg-2);
		font-size: 11px;
		font-weight: 600;
		line-height: 1.45;
	}
	.rb-ds-hidden-size {
		color: var(--rb-fg-2);
		font-size: 11.5px;
		font-variant-numeric: tabular-nums;
	}
	.rb-ds-hidden-reason {
		min-width: 0;
		color: var(--rb-fg-2);
		font-size: 11.5px;
	}
}
</style>
