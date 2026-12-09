<template>
	<a v-if="href" class="rb-alert-link" :href :aria-label="`Open alert #${alertId}`" data-test="alert-link" @click="go">
		<slot>Alert #{{ alertId }}</slot>
	</a>
	<span v-else>
		<slot>Alert #{{ alertId }}</slot>
	</span>
</template>

<script setup lang="ts">
// RB-14: an alert id the builder shows ("Alert #42", "#42") as a real link to CoPilot's alert page: a plain click opens
// it in this app (the router), a modified or middle click is the browser's (a new tab), as ModalPageButton does. Plain
// text when there is no router (a component mounted on its own) or the id isn't a positive whole number.
import { computed, inject } from "vue"
import { routerKey } from "vue-router"
import { useNavigation } from "@/composables/useNavigation"

const { alertId } = defineProps<{ alertId: number }>()

const router = inject(routerKey, null)
const nav = router ? useNavigation() : null

const route = computed(() => (nav && Number.isSafeInteger(alertId) && alertId > 0 ? nav.routeIncidentManagementAlerts(alertId) : null))
// A router that can't resolve the alert page (none registered by that name) leaves the id as text.
const href = computed(() => {
	if (!route.value) return null
	try {
		return route.value.href()
	} catch {
		return null
	}
})

function go(event: MouseEvent) {
	// Let the browser handle a modified click (new tab / window) on the link itself.
	if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
	event.preventDefault()
	route.value?.navigate()
}
</script>

<style scoped lang="scss">
.rb-alert-link {
	color: var(--rb-ink-primary);
	text-decoration: underline;
	text-underline-offset: 2px;
	overflow-wrap: anywhere;
	cursor: pointer;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
		border-radius: 2px;
	}
}
</style>
