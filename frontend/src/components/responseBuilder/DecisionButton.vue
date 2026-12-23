<template>
	<button
		type="button"
		class="rbc-btn rb-dbtn"
		:class="[tone ? `rbc-btn--${tone}` : null, { 'rbc-btn--s': small }]"
		:disabled
		:aria-disabled="loading ? 'true' : undefined"
		:aria-busy="loading ? 'true' : undefined"
		@click="onClick"
	>
		<Icon v-if="loading" name="carbon:circle-dash" :size="small ? 13 : 15" class="rb-dbtn-spin" />
		<Icon v-else-if="icon" :name="icon" :size="small ? 13 : 15" />
		<span class="rb-dbtn-label"><slot /></span>
	</button>
</template>

<script setup lang="ts">
// A decision's button (Approve, Deny, an answer, Re-run, Open run): the Console button (console.scss `.rbc-btn`) on a
// native <button>, with the one state the primitive lacks: `loading`, while its own request is in flight. It then
// shows a turning glyph in the icon's place, says so to a screen reader (aria-busy) and takes no second click, while
// staying focusable (aria-disabled, never `disabled`: the focus would be lost with it).
import Icon from "@/components/common/Icon.vue"

const props = defineProps<{
	/** The Console variant: `errf` (filled, a change), `ter` (filled quiet), `q` (text), `pri`; none is the outlined one. */
	tone?: "errf" | "err" | "ter" | "q" | "pri"
	/** 22px, for a card inside a pane. */
	small?: boolean
	icon?: string
	loading?: boolean
	disabled?: boolean
}>()

const emit = defineEmits<{ click: [event: MouseEvent] }>()

function onClick(event: MouseEvent) {
	if (props.loading || props.disabled) return
	emit("click", event)
}
</script>

<style scoped lang="scss">
.rb-dbtn {
	// a long answer or label wraps inside its button, never cut
	max-width: 100%;
	flex: 0 1 auto;
}
.rb-dbtn-label {
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-dbtn-spin {
	animation: rb-dbtn-spin 0.9s linear infinite;
}
@keyframes rb-dbtn-spin {
	to {
		transform: rotate(360deg);
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-dbtn-spin {
		animation: none;
	}
}
</style>
