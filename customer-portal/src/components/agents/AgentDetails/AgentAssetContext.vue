<template>
	<div data-testid="agent-asset-context">
		<n-alert v-if="error" type="error" :bordered="false" data-testid="agent-asset-context-error">
			{{ error }}
		</n-alert>

		<section
			v-else
			class="border-default bg-default @container overflow-hidden rounded-lg border"
			:aria-busy="loading"
		>
			<header class="bg-secondary border-default flex items-baseline justify-between gap-2 border-b px-4 py-2">
				<span class="text-tertiary text-xs font-medium tracking-wider uppercase">
					{{ $t("agents.assetContext.heading") }}
				</span>
				<span class="text-tertiary text-xs">{{ $t("agents.assetContext.bySoc") }}</span>
			</header>

			<div v-if="loading" class="p-3">
				<n-skeleton text :repeat="2" />
			</div>
			<p
				v-else-if="nothingRecorded"
				class="text-secondary px-4 py-3 text-sm"
				data-testid="agent-asset-context-empty"
			>
				{{ $t("agents.assetContext.empty") }}
			</p>
			<!-- Read-only: the SOC records these. Its tags and notes never come to the portal. -->
			<dl v-else class="grid grid-cols-1 gap-x-6 gap-y-3 px-4 py-3 @xl:grid-cols-2">
				<div
					v-for="field of fields"
					:key="field.key"
					class="flex min-w-0 flex-col gap-1"
					:data-testid="`asset-${field.key}`"
				>
					<dt class="text-secondary text-xs">{{ field.label }}</dt>
					<dd v-if="field.key === 'services' && services.length" class="flex flex-wrap gap-1.5">
						<n-tag v-for="service of services" :key="service" size="small" :bordered="false">
							<bdi>{{ service }}</bdi>
						</n-tag>
					</dd>
					<dd v-else-if="field.value" class="text-default text-sm break-words">
						<bdi>{{ field.value }}</bdi>
					</dd>
					<dd v-else class="text-secondary text-sm">—</dd>
				</div>
			</dl>
		</section>
	</div>
</template>

<script setup lang="ts">
import type { PortalAssetContext } from "@/types/agents"
import type { ApiError } from "@/types/common"
import { NAlert, NSkeleton, NTag } from "naive-ui"
import { computed, onBeforeMount, ref } from "vue"
import { useI18n } from "vue-i18n"
import Api from "@/api"
import { useLatestRequest } from "@/composables/common/useLatestRequest"
import { getApiErrorMessage } from "@/utils"

/**
 * What the SOC recorded about the asset (#1410): its role, the services it runs, its owner and
 * business unit. Read-only in the portal; its criticality is the select beside the agent's fields.
 */

const { agentId } = defineProps<{ agentId: string }>()

const { t } = useI18n()
const { loading, run } = useLatestRequest()
const context = ref<PortalAssetContext | null>(null)
const error = ref<string | null>(null)

const clean = (value: string | null | undefined) => value?.trim() || null

// Each once: they key the tags.
const services = computed(() => [...new Set((context.value?.services ?? []).map(s => s.trim()).filter(Boolean))])

const fields = computed(() => [
	{ key: "role", label: t("agents.assetContext.role"), value: clean(context.value?.role) },
	{ key: "services", label: t("agents.assetContext.services"), value: services.value.join(", ") || null },
	{ key: "owner", label: t("agents.assetContext.owner"), value: clean(context.value?.owner) },
	{ key: "business_unit", label: t("agents.assetContext.businessUnit"), value: clean(context.value?.business_unit) }
])

const nothingRecorded = computed(() => fields.value.every(field => !field.value))

onBeforeMount(() => {
	error.value = null
	run(
		async signal => {
			context.value = (await Api.agents.getAssetContext(agentId, signal)).data.asset_context ?? null
		},
		err => {
			error.value = getApiErrorMessage(err as ApiError) || t("agents.assetContext.loadFailed")
		}
	)
})
</script>
