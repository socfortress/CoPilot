<template>
	<div class="rb-inuse" data-testid="rb-in-use">
		<p class="rb-inuse-message">{{ message }}</p>
		<ul v-if="parents.length" class="rb-inuse-list" aria-label="Saved playbooks that use it">
			<li v-for="p in parents" :key="p.id" class="rb-inuse-row">
				<span class="rb-inuse-name">{{ visibleText(p.name) }}</span>
				<span v-if="p.created_by" class="rb-inuse-meta">created by {{ visibleText(p.created_by) }}</span>
				<span class="rb-inuse-ask" :class="{ 'rb-inuse-ask--own': p.can_edit }">{{ askWhom(p) }}</span>
			</li>
		</ul>
		<p v-if="hidden > 0" class="rb-inuse-hidden">
			{{ hidden }} more in customers you can't see
		</p>
		<p class="rb-inuse-note" data-testid="rb-in-use-note">{{ inUseNote(action, storedScope) }}</p>
	</div>
</template>

<script setup lang="ts">
// D36: R20's 409 `in_use`, shown inside a dialog: the server's message, then every parent the caller can see (its
// name and creator are untrusted text: mustache through visibleText, whole and wrapping, never cut), whom to ask
// about it, how many more there are in customers the caller can't see, and what the refusal left unchanged (a
// refused move refused the whole save: libraryErrors.inUseNote).
import type { InUseAction } from "./libraryErrors"
import type { PlaybookInUseParent } from "@/types/playbooks.d"
import { askWhom, inUseNote } from "./libraryErrors"
import { visibleText } from "./untrustedText"

withDefaults(
	defineProps<{
		message: string
		parents: PlaybookInUseParent[]
		hidden: number
		action?: InUseAction
		storedScope?: string | null
	}>(),
	{ action: "delete", storedScope: null }
)
</script>

<style scoped lang="scss">
.rb-inuse {
	overflow-wrap: anywhere;
	font-size: 13px;
	line-height: 1.5;
	.rb-inuse-message {
		margin: 0 0 8px;
	}
	.rb-inuse-list {
		margin: 0 0 8px;
		padding: 0;
		list-style: none;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.rb-inuse-row {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px 10px;
		padding: 6px 8px;
		border: 1px solid var(--border-color, rgba(128, 128, 128, 0.3));
		border-radius: 6px;
		min-width: 0;
	}
	.rb-inuse-name {
		font-weight: 600;
		min-width: 0;
		white-space: pre-wrap;
	}
	.rb-inuse-meta,
	.rb-inuse-ask {
		font-size: 12px;
		opacity: 0.85;
		min-width: 0;
	}
	.rb-inuse-ask--own {
		font-weight: 600;
		opacity: 1;
	}
	.rb-inuse-hidden,
	.rb-inuse-note {
		margin: 0 0 6px;
		font-size: 12px;
	}
	.rb-inuse-note {
		font-weight: 600;
	}
}
</style>
