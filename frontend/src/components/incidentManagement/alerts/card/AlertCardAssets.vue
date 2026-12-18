<template>
	<n-popover
		v-if="assets.length"
		v-model:show="show"
		trigger="click"
		placement="bottom-start"
		to="body"
		:show-arrow="false"
		:style="{ padding: 0 }"
	>
		<template #trigger>
			<AlertCardField label="Assets" :extra="assets.length" :open="show" data-testid="alert-card-assets">
				<span class="text-default min-w-0 truncate font-mono text-[12.5px]">{{ assets[0].asset_name }}</span>
				<span v-if="assets.length > 1" class="text-primary shrink-0 font-mono text-xs">
					+{{ assets.length - 1 }}
				</span>
			</AlertCardField>
		</template>

		<AlertCardPanel title="Assets" :count="assets.length">
			<template v-if="assets.length > SEARCH_FROM" #search>
				<n-input v-model:value="search" size="small" placeholder="Find an asset" clearable aria-label="Find an asset" />
			</template>
			<div v-for="asset of filtered" :key="asset.id" class="panel-row" data-testid="alert-card-asset-row">
				<span class="panel-row-name">
					<span class="truncate font-mono">{{ asset.asset_name }}</span>
					<CriticalityTag v-if="contextOf(asset.id)" :criticality="contextOf(asset.id)?.criticality" />
				</span>
				<EntityDetailsButton
					size="tiny"
					:view-show-label="false"
					:route="routeIncidentManagementAlertAsset(alertId, asset.id)"
					@view="openAsset(asset)"
				/>
			</div>
			<div v-if="!filtered.length" class="panel-empty">No asset matches “{{ search }}”.</div>
		</AlertCardPanel>
	</n-popover>
	<AlertCardField v-else label="Assets" :extra="0" :interactive="false">
		<span class="text-secondary">None</span>
	</AlertCardField>

	<n-modal
		v-model:show="showAsset"
		preset="card"
		content-class="p-0!"
		:style="{ maxWidth: 'min(825px, 90vw)', minHeight: 'min(550px, 90vh)', overflow: 'hidden' }"
		:bordered="false"
		:title="selectedAsset ? truncate(selectedAsset.asset_name, { length: 50 }) : ''"
		segmented
	>
		<template #header-extra>
			<ModalPageButton
				:route="selectedAsset ? routeIncidentManagementAlertAsset(alertId, selectedAsset.id) : null"
				label="Open the asset's page"
				@navigate="showAsset = false"
			/>
		</template>
		<AlertAssetOverview v-if="selectedAsset" :asset="selectedAsset" />
	</n-modal>
</template>

<script setup lang="ts">
// The alert card's Assets cell: the first asset and "+N"; a click lists them all, with the criticality
// of the agent each was matched to (#1410), each viewable in a modal or on its page.
import type { AlertAsset } from "@/types/incidentManagement/alerts"
import truncate from "lodash/truncate"
import { NInput, NModal, NPopover } from "naive-ui"
import { computed, defineAsyncComponent, ref, watch } from "vue"
import CriticalityTag from "@/components/agents/assetContext/CriticalityTag.vue"
import EntityDetailsButton from "@/components/common/EntityDetailsButton.vue"
import ModalPageButton from "@/components/common/ModalPageButton.vue"
import { useNavigation } from "@/composables/useNavigation"
import { useAlertAssetContext } from "../useAlertAssetContext"
import AlertCardField from "./AlertCardField.vue"
import AlertCardPanel from "./AlertCardPanel.vue"

const { alertId, assets } = defineProps<{ alertId: number; assets: AlertAsset[] }>()

const AlertAssetOverview = defineAsyncComponent(() => import("../AlertAssetOverview.vue"))

const SEARCH_FROM = 5
const { routeIncidentManagementAlertAsset } = useNavigation()
const { assets: contexts, load } = useAlertAssetContext()
const show = ref(false)
const search = ref("")
const showAsset = ref(false)
const selectedAsset = ref<AlertAsset | null>(null)
let contextLoaded = false

const filtered = computed(() => {
	const needle = search.value.trim().toLowerCase()
	if (!needle) return assets
	return assets.filter(a => a.asset_name.toLowerCase().includes(needle))
})

/** The agent an asset was matched to; none when it matched no agent, so no "Not set" is invented. */
function contextOf(assetId: number) {
	const context = contexts.value.find(c => c.asset_id === assetId)
	return context?.agent_id ? context : null
}

function openAsset(asset: AlertAsset) {
	selectedAsset.value = asset
	show.value = false
	showAsset.value = true
}

watch(show, open => {
	if (!open) {
		search.value = ""
		return
	}
	if (!contextLoaded) {
		contextLoaded = true
		load(alertId)
	}
})
</script>
