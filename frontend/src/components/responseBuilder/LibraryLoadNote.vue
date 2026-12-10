<template>
	<p v-if="view.error" class="rb-libload-error" role="alert" data-test="library-error">
		<Icon name="carbon:warning-alt" :size="13" />
		<span>{{ view.error }}</span>
		<n-button size="tiny" tertiary :loading="view.retrying" data-test="library-retry" @click="emit('retry')">Retry</n-button>
	</p>
	<p v-else-if="view.stale" class="rb-libload-note" role="status" data-test="library-stale">
		<Icon name="carbon:information" :size="13" />
		<span>{{ view.stale }}</span>
		<n-button size="tiny" tertiary :loading="view.retrying" data-test="library-stale-retry" @click="emit('retry')">Retry</n-button>
	</p>
</template>

<script setup lang="ts">
// RB-31: why the playbook library isn't listed (the server's message, as text, with Retry), or that a list still
// shown is from an earlier read because the last one failed. Shared by the Library drawer's Templates and Saved tabs
// and the sub-playbook picker. Renders nothing while the read is fine or a first read is in flight; a Retry in flight
// keeps the note, its button showing it works (a loading button ignores clicks but keeps its focus).
import type { LibraryLoadView } from "./libraryLoad"
import { NButton } from "naive-ui"
import Icon from "@/components/common/Icon.vue"

defineProps<{ view: LibraryLoadView }>()
const emit = defineEmits<{ retry: [] }>()
</script>

<style scoped lang="scss">
.rb-libload-error,
.rb-libload-note {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	margin: 6px 0;
	padding: 6px 9px;
	border-radius: 7px;
	font-size: 12px;
	line-height: 1.45;
	overflow-wrap: anywhere;
	min-width: 0;
	span {
		min-width: 0;
		flex: 1 1 180px;
	}
}
.rb-libload-error {
	border: 1px solid var(--error-color);
	background: color-mix(in srgb, var(--error-color) 8%, transparent);
	color: var(--rb-ink-error);
}
.rb-libload-note {
	border: 1px solid var(--rb-line);
	color: var(--rb-fg-2);
}
</style>
