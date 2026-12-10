<template>
	<div v-if="view || showButton" class="rb-cf" data-test="catalog-freshness">
		<span v-if="view" class="rb-cf-time" :title="view.title" data-test="catalog-freshness-time">
			<Icon name="carbon:time" :size="12" />
			{{ visibleText(view.text) }}
		</span>
		<span v-if="view?.stale" class="rb-cf-stale" role="status" data-test="catalog-freshness-stale">
			<Icon name="carbon:warning-alt" :size="12" />
			{{ visibleText(view.stale) }}
		</span>
		<button
			v-if="showButton"
			type="button"
			class="rb-cf-btn"
			data-test="catalog-refresh"
			:aria-disabled="refreshing ? 'true' : 'false'"
			:aria-busy="refreshing ? 'true' : 'false'"
			:title="buttonTitle"
			@click="refresh"
		>
			<Icon name="carbon:renew" :size="12" />
			{{ refreshing ? "Re-reading from the source" : "Re-read from source" }}
		</button>
	</div>
</template>

<script setup lang="ts">
// RB-16: when a catalogue app's inventory was read ("Read 4 min ago", local time, UTC in the title), a stale copy said
// plainly, and for an admin a "Re-read from source" that asks the source now instead of CoPilot's cached copy. Anyone
// else never sees the button; a refusal (403) is read message-first and said as the app's "Couldn't refresh" note.
import type { CatalogHandle, RefreshableSource } from "./useCatalog"
import { useIntervalFn, useNow } from "@vueuse/core"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useAuthStore } from "@/stores/auth"
import { actionsFreshness, canRefresh, shuffleFreshness } from "./catalogFreshness"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	catalog: CatalogHandle
	source: RefreshableSource
}>()

const store = useAuthStore()
const isAdmin = computed(() => store.isAdmin === true)
// "4 min ago" moves on its own; stopped with the component
const now = useNow({ scheduler: cb => useIntervalFn(cb, 30000) })

const times = computed(() => props.catalog.sourceTimes(props.source))
const refreshing = computed(() => times.value?.refreshing === true)

const view = computed(() => {
	const nowMs = now.value.getTime()
	if (props.source === "actions") return actionsFreshness(props.catalog.sources.value.actions.data, times.value, nowMs)
	return shuffleFreshness(times.value, nowMs)
})

const offerRefresh = computed(() =>
	canRefresh(props.source, isAdmin.value, { actions: props.catalog.sources.value.actions, shuffle: props.catalog.sources.value.shuffle })
)

// the button stays (disabled, "Re-reading") while its re-read runs, so focus and the sign that it runs are kept; only an
// admin can have started one
const showButton = computed(() => offerRefresh.value || (isAdmin.value && refreshing.value))

const buttonTitle = computed(() => {
	if (props.source === "actions") return "Ask the CoPilot Action service for its inventory now (admins only)"
	const customer = props.catalog.shuffleCustomer.value ?? ""
	return visibleText(`Ask ${customer}'s Shuffle for its apps, workflows and runners now (admins only)`)
})

function refresh() {
	if (refreshing.value) return
	void props.catalog.refreshFromSource(props.source)
}
</script>

<style scoped lang="scss">
.rb-cf {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 10px;
	min-width: 0;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-cf-time,
.rb-cf-stale {
	display: inline-flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-cf-stale {
	font-weight: 600;
	color: var(--rb-ink-warning);
}
.rb-cf-btn {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	padding: 0 6px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 11.5px;
	font-weight: 600;
	cursor: pointer;
	&:hover:not([aria-disabled="true"]) {
		border-color: var(--primary-color);
	}
	&[aria-disabled="true"] {
		cursor: progress;
		opacity: 0.6;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
</style>
