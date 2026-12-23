<template>
	<div v-if="state" ref="root" class="rb-hist-more" data-test="history-more">
		<p v-if="view.error" class="rb-hist-error" role="alert" data-test="history-error">
			<Icon name="carbon:warning-alt" :size="13" />
			<span>{{ view.error }}</span>
			<n-button size="tiny" tertiary data-test="history-retry" @click="emit('retry')">Retry</n-button>
		</p>
		<p v-if="view.notice" class="rb-hist-note" role="status" data-test="history-notice">
			<Icon name="carbon:information" :size="13" />
			<span>{{ view.notice }}</span>
		</p>
		<p v-if="view.noneYet" class="rb-hist-note" data-test="history-none-yet">
			<Icon name="carbon:information" :size="13" />
			<span>{{ HISTORY_NONE_YET }}</span>
		</p>
		<!-- what the last "Load older" did: in the Debugger the runs go into a closed menu, so it is said here -->
		<p v-if="view.olderAdded != null" class="rb-hist-note" role="status" tabindex="-1" data-test="history-older-added">
			<Icon name="carbon:information" :size="13" />
			<span>{{ olderAddedText(view.olderAdded, where ?? "the list") }}</span>
		</p>
		<!-- not disabled while it loads (that would drop the focus it holds): the store ignores a second click -->
		<n-button
			v-if="view.canLoadOlder"
			size="tiny"
			quaternary
			class="rb-hist-older"
			data-test="history-load-older"
			:loading="view.loadingOlder"
			@click="older"
		>
			<template #icon><Icon name="carbon:chevron-down" :size="13" /></template>
			{{ HISTORY_LOAD_OLDER }}
		</n-button>
		<p v-if="view.end" class="rb-hist-note" tabindex="-1" data-test="history-end">
			<Icon name="carbon:checkmark" :size="13" />
			<span>{{ HISTORY_END }}</span>
		</p>
		<p v-if="view.olderError" class="rb-hist-error" role="alert" tabindex="-1" data-test="history-older-error">
			<Icon name="carbon:warning-alt" :size="13" />
			<span>{{ view.olderError }}</span>
			<n-button size="tiny" tertiary data-test="history-older-retry" @click="older">Retry</n-button>
		</p>
	</div>
</template>

<script setup lang="ts">
// RB-18D: what a Recent runs list shows below its rows: why it couldn't load (with Retry, never an empty "No runs
// yet."), that it was loaded again from the start, and "Load older runs" while the server says older runs exist, with
// what it added, its own failure and Retry, and a line once the oldest run is listed. Shared by the Library's Recent
// runs tab and the Debugger's Recent runs select (`where` names where the runs went). When the button that held focus
// goes away (nothing older is left), focus moves to the line that replaced it, never to the page. Every server text is
// shown as text. Nothing renders without a state (an older builder context).
import type { RunHistoryState } from "./runHistory"
import { NButton } from "naive-ui"
import { computed, nextTick, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { HISTORY_END, HISTORY_LOAD_OLDER, HISTORY_NONE_YET, historyView, olderAddedText } from "./runHistory"

const props = defineProps<{ state?: RunHistoryState | null; count: number; where?: string }>()
const emit = defineEmits<{ retry: []; older: [] }>()

const view = computed(() => historyView(props.state, props.count))
const root = ref<HTMLElement | null>(null)
let focusAfterOlder = false

function older() {
	focusAfterOlder = true
	emit("older")
}

// Once an older read settles: if the control that held focus is gone, focus the line that says what happened.
watch(
	() => view.value.loadingOlder,
	(now, was) => {
		if (now || !was || !focusAfterOlder) return
		focusAfterOlder = false
		void nextTick(() => {
			const el = root.value
			if (!el || typeof document === "undefined") return
			const active = document.activeElement
			if (active && active !== document.body && active.isConnected) return
			const target =
				el.querySelector<HTMLElement>("[data-test='history-end']") ??
				el.querySelector<HTMLElement>("[data-test='history-older-error']") ??
				el.querySelector<HTMLElement>("[data-test='history-older-added']") ??
				el.querySelector<HTMLElement>("[data-test='history-load-older']")
			target?.focus()
		})
	}
)
</script>

<style scoped lang="scss">
.rb-hist-more { display: flex; flex-direction: column; align-items: flex-start; gap: 8px; margin-top: 8px; min-width: 0; }
.rb-hist-error,
.rb-hist-note {
	display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 0; padding: 6px 9px; border-radius: var(--rb-rs);
	font-size: 12px; line-height: 1.4; overflow-wrap: anywhere; min-width: 0; align-self: stretch;
	span { min-width: 0; flex: 1 1 180px; }
	&:focus { outline: none; }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
}
.rb-hist-error {
	border: 1px solid color-mix(in srgb, var(--error-color) 32%, transparent);
	background: color-mix(in srgb, var(--error-color) 9%, transparent);
	color: var(--rb-ink-error);
}
.rb-hist-note { border: 1px solid var(--rb-hair); color: var(--rb-fg-2); }
/* the Console's small button: 22px, the small radius */
.rb-hist-older { --n-border-radius: var(--rb-rs) !important; --n-font-size: 12px !important; }
</style>
