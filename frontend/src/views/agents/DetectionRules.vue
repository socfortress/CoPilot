<template>
	<div class="page page-wrapped page-mobile-full page-without-footer flex flex-col">
		<n-tabs v-model:value="tab" type="line" animated class="detection-rules-tabs min-h-0 grow">
			<n-tab-pane name="files" tab="Rule files" display-directive="show:lazy">
				<RuleFiles />
			</n-tab-pane>
			<!-- The SOCFortress Wazuh rule packs (#1447): every route behind it is an admin's -->
			<n-tab-pane v-if="isAdmin" name="packs" tab="SOCFortress packs" display-directive="show:lazy">
				<n-scrollbar class="h-full">
					<RulePacks />
				</n-scrollbar>
			</n-tab-pane>
		</n-tabs>
	</div>
</template>

<script setup lang="ts">
import { NScrollbar, NTabPane, NTabs } from "naive-ui"
import { computed } from "vue"
import { useRoute, useRouter } from "vue-router"
import RuleFiles from "@/components/wazuhRulePacks/RuleFiles.vue"
import RulePacks from "@/components/wazuhRulePacks/RulePacks.vue"
import { useAuthStore } from "@/stores/auth"

const route = useRoute()
const router = useRouter()
const isAdmin = computed(() => useAuthStore().isAdmin)

// ?tab=packs opens the SOCFortress packs (the release notification links it); switching tabs replaces the URL
const tab = computed<"files" | "packs">({
	get: () => (route.query.tab === "packs" && isAdmin.value ? "packs" : "files"),
	set: value => {
		const { pack: _pack, ...query } = route.query
		router.replace({ query: value === "packs" ? { ...query, tab: "packs" } : { ...query, tab: undefined } })
	}
})
</script>

<style lang="scss" scoped>
.detection-rules-tabs {
	display: flex;
	flex-direction: column;

	:deep(.n-tabs-pane-wrapper) {
		flex-grow: 1;
		min-height: 0;
		display: flex;
		flex-direction: column;
	}

	:deep(.n-tab-pane) {
		flex-grow: 1;
		min-height: 0;
		display: flex;
		flex-direction: column;
	}
}
</style>
