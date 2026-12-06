<template>
	<div v-if="alert.assets?.length" class="flex flex-col gap-2">
		<CardEntity v-for="asset in alert.assets" :key="asset.id" size="small" embedded>
			<template #header-main>#{{ asset.id }} - {{ asset.asset_name }}</template>
			<template #header-extra>{{ asset.index_name }}</template>
			<template v-if="asset.agent_id || asset.velociraptor_id" #default>
				<div class="flex flex-wrap gap-2">
					<Chip
						v-if="asset.agent_id"
						size="small"
						:value="asset.agent_id"
						:label="$t('alerts.assets.agentId')"
					/>
					<Chip
						v-if="asset.velociraptor_id"
						size="small"
						:value="asset.velociraptor_id"
						:label="$t('alerts.assets.velociraptorId')"
					/>
				</div>
			</template>
		</CardEntity>
	</div>

	<n-card v-else-if="alert.asset_name" size="small">
		<template #header>
			<div class="text-secondary text-sm">{{ $t("alerts.assets.assetName") }}</div>
		</template>
		{{ alert.asset_name }}
	</n-card>

	<n-empty v-else :description="$t('alerts.assets.empty')" class="min-h-50 justify-center" />
</template>

<script setup lang="ts">
import type { Alert } from "@/types/alerts"
import { NCard, NEmpty } from "naive-ui"
import CardEntity from "@/components/common/cards/CardEntity.vue"
import Chip from "@/components/common/Chip.vue"

defineProps<{
	alert: Alert
}>()
</script>
