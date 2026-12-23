<template>
	<p v-if="view.error" class="rbc-al rbc-al--err rb-libload-error" role="alert" data-test="library-error">
		<Icon name="carbon:warning-alt" :size="16" class="rbc-al-icon" />
		<span>{{ view.error }}</span>
		<n-button size="tiny" tertiary :loading="view.retrying" data-test="library-retry" @click="emit('retry')">Retry</n-button>
	</p>
	<p v-else-if="view.stale" class="rbc-al rbc-al--warn rb-libload-note" role="status" data-test="library-stale">
		<Icon name="carbon:information" :size="16" class="rbc-al-icon" />
		<span>{{ view.stale }}</span>
		<n-button size="tiny" tertiary :loading="view.retrying" data-test="library-stale-retry" @click="emit('retry')">Retry</n-button>
	</p>
</template>

<script setup lang="ts">
// RB-31: why the playbook library isn't listed (the server's message, as text, with Retry), or that a list still
// shown is from an earlier read because the last one failed. Shared by the library page (above its list) and the
// sub-playbook picker. Drawn as the Console look's notice (console.scss `.rbc-al`): the error tone, or the warning
// tone for a stale list. Renders nothing while the read is fine or a first read is in flight; a Retry in flight
// keeps the note, its button showing it works (a loading button ignores clicks but keeps its focus).
import type { LibraryLoadView } from "./libraryLoad"
import { NButton } from "naive-ui"
import Icon from "@/components/common/Icon.vue"

defineProps<{ view: LibraryLoadView }>()
const emit = defineEmits<{ retry: [] }>()
</script>

<style scoped lang="scss">
/* the notice's look comes from .rbc-al; here only how its three parts share the line (the text wraps, Retry stays whole) */
.rb-libload-error,
.rb-libload-note {
	flex-wrap: wrap;
	align-items: center;
	margin: 6px 0;
	font-size: 12px;
	overflow-wrap: anywhere;
	min-width: 0;
	span {
		min-width: 0;
		flex: 1 1 180px;
	}
}
</style>
