<template>
	<span v-if="keys.length || whole" class="rb-dest-keys" :class="{ dense, headless }" data-test="shuffle-dest-keys">
		<span v-if="!headless" class="rb-dest-keys-head">
			<Icon name="carbon:data-share" :size="12" />
			<span>{{ DEST_KEYS_LABEL }}</span>
		</span>
		<span v-if="keys.length" class="rb-dest-keys-list">
			<span v-for="(k, i) in keys" :key="i" class="rb-dest-key" data-test="shuffle-dest-key">
				<bdi>{{ visibleText(destKeyRoute(k)) }}</bdi>
			</span>
		</span>
		<span v-if="keys.length >= MAX_FLOW_ROUTES" class="rb-dest-keys-cap" data-test="shuffle-dest-cap">{{ DEST_KEYS_CAP_TEXT }}</span>
		<span v-if="whole" class="rb-dest-keys-whole" data-test="shuffle-dest-whole">
			<Icon name="carbon:warning-alt" :size="12" />
			<span>{{ keys.length ? WHOLE_ARGUMENT_TEXT : WHOLE_ARGUMENT_NO_KEYS_TEXT }}</span>
		</span>
	</span>
</template>

<script setup lang="ts">
// SBD-4: where a Shuffle workflow's steps send CoPilot's argument, from the workflow listing (SB-2 `dest_keys`, key names
// only, and `whole_argument_to_destination`), so the picker, the catalogue row and the documentation say it before the
// workflow is placed. Built from spans (block / flex), so it is valid inside the workflow picker's <button>. Every key
// is untrusted text: mustache through visibleText inside a <bdi>, never markup, never cut.
import Icon from "@/components/common/Icon.vue"
import { DEST_KEYS_CAP_TEXT, DEST_KEYS_LABEL, destKeyRoute, MAX_FLOW_ROUTES, WHOLE_ARGUMENT_NO_KEYS_TEXT, WHOLE_ARGUMENT_TEXT } from "./shuffle"
import { visibleText } from "./untrustedText"

// headless: the caller already titles it (ActionDoc's own h3), so it isn't said twice
withDefaults(defineProps<{ keys: readonly string[]; whole: boolean; dense?: boolean; headless?: boolean }>(), {
	dense: false,
	headless: false
})
</script>

<style scoped lang="scss">
.rb-dest-keys {
	display: flex;
	flex-direction: column;
	gap: 3px;
	margin: 8px 0 0;
	min-width: 0;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	text-align: left;
	overflow-wrap: anywhere;
	.rb-dest-keys-head {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-weight: 600;
		color: var(--rb-fg);
	}
	.rb-dest-keys-list {
		display: flex;
		flex-wrap: wrap;
		gap: 3px 6px;
		min-width: 0;
	}
	.rb-dest-key {
		display: inline-block;
		max-width: 100%;
		padding: 0 6px;
		border: 1px solid var(--rb-line);
		border-radius: 6px;
		background: var(--rb-sunken);
		font-family: var(--rb-mono);
		font-size: 11px;
		line-height: 18px;
		color: var(--rb-fg);
		overflow-wrap: anywhere;
		white-space: pre-wrap;
	}
	.rb-dest-keys-cap {
		display: block;
	}
	.rb-dest-keys-whole {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		color: var(--rb-ink-warning);
	}
	&.headless {
		margin-top: 0;
	}
	&.dense {
		margin-top: 4px;
		font-size: 11px;
	}
}
</style>
