<template>
	<!-- `live` (the run view's one copy): the status region is always there and only its content comes and goes, so a
	     screen reader announces it once; the copies inside panes (compact) carry no live role, never a second announcement -->
	<div v-if="live || notice" :role="live ? 'status' : undefined" :data-testid="live ? 'rb-run-unavailable-live' : undefined">
		<div v-if="notice" class="rb-unavail" :class="{ 'rb-unavail--compact': compact }" data-testid="rb-run-unavailable">
			<Icon name="carbon:view-off" :size="14" class="rb-unavail-icon" />
			<div class="rb-unavail-lines">
				<p v-for="(line, i) in notice.lines" :key="i" class="rb-unavail-line" :class="{ 'is-first': i === 0 }">{{ visibleText(line) }}</p>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
// RB-28D: the open run's read answered 404 (RB-28: the analyst may no longer view it, their customers or alert tags
// changed, or they only shared the launcher's name). Nothing reads it again and its decision cards are gone; this says
// why, in the run view (TopBar) and the Debugger. The server's text, when it sent one, comes first, then the fixed
// sentence (runState.runUnavailableNotice). Untrusted text: mustache through visibleText, never markup.
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { visibleText } from "./untrustedText"

defineProps<{ compact?: boolean; live?: boolean }>()

// Read defensively: a partial context (a spec's stub) renders nothing.
const ctx = useBuilderContext()
const notice = computed(() => ctx.runUnavailableNotice?.value ?? null)
</script>

<style scoped lang="scss">
// the run view's copy is a band across the stage; the copies inside panes (compact) are the Console notice
.rb-unavail {
	display: flex;
	align-items: flex-start;
	gap: 8px;
	padding: 7px 14px;
	font-size: 12px;
	line-height: 1.4;
	border-bottom: 1px solid var(--rb-hair);
	overflow-wrap: anywhere;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) 9%, transparent);
	box-shadow: inset 3px 0 0 var(--warning-color);
	.rb-unavail-icon {
		flex-shrink: 0;
		margin-top: 2px;
	}
	.rb-unavail-lines {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.rb-unavail-line {
		margin: 0;
		color: var(--rb-fg-2);
		&:last-child {
			font-weight: 600;
			color: var(--rb-ink-warning);
		}
	}
	&.rb-unavail--compact {
		margin: 6px 0;
		padding: 9px 10px;
		border: 1px solid color-mix(in srgb, var(--warning-color) 32%, transparent);
		border-radius: var(--rb-r);
		box-shadow: none;
	}
}
</style>
