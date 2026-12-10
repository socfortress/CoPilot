<template>
	<div class="rb-sh-cred" role="note" data-test="shuffle-credential-setup">
		<Icon name="carbon:password" :size="13" />
		<span class="rb-sh-cred-text">
			{{ visibleText(appName) }} needs a saved credential and this customer's Shuffle org has none.
			<a v-if="href" :href target="_blank" rel="noopener noreferrer" data-test="sh-cred-link">Add the credential in Shuffle</a>
			<span v-else data-test="sh-cred-text">Add the credential in this customer's Shuffle.</span>
		</span>
	</div>
</template>

<script setup lang="ts">
// SH8: an app that needs a credential the customer's Shuffle org has none of. The credential is added in Shuffle,
// never in CoPilot: the server's link to that page is shown only when it is a plain http(s) URL, else the words alone.
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { safeWebUrl } from "./shuffleLibrary"
import { visibleText } from "./untrustedText"

const props = defineProps<{ appName: string; url: string | null | undefined }>()

const href = computed(() => safeWebUrl(props.url))
</script>

<style scoped lang="scss">
.rb-sh-cred {
	display: flex;
	align-items: flex-start;
	gap: 6px;
	margin: 6px 0;
	padding: 6px 10px;
	border-radius: 8px;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
	min-width: 0;
	overflow-wrap: anywhere;
	.rb-sh-cred-text {
		min-width: 0;
	}
	a {
		color: var(--rb-ink-primary);
		font-weight: 600;
		text-decoration: underline;
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 1px;
		}
	}
}
</style>
