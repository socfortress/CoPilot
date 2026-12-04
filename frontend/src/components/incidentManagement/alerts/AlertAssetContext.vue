<template>
	<CardKV v-if="failure || shown.length" data-testid="alert-asset-context">
		<template #key>asset context</template>
		<template #value>
			<div v-if="failure" class="flex flex-wrap items-center gap-3 font-sans text-sm">
				<span class="text-secondary">{{ failure }}</span>
				<n-button size="tiny" @click="load()">Try again</n-button>
			</div>

			<div v-else class="flex flex-col gap-3 font-sans">
				<div
					v-for="asset of visible"
					:key="asset.asset_id"
					class="flex flex-col gap-1"
					data-testid="alert-asset-context-row"
				>
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1.5">
						<a
							v-if="asset.agent_id"
							:href="routeAgent(asset.agent_id).href()"
							class="text-primary font-mono text-sm"
							@click="follow($event, asset.agent_id)"
						>
							{{ asset.hostname || asset.asset_name }}
							<Icon :name="LinkIcon" :size="12" class="relative top-0.5" />
						</a>
						<span v-else class="font-mono text-sm">{{ asset.asset_name }}</span>

						<template v-if="asset.agent_id">
							<CriticalityTag :criticality="asset.criticality" />
							<span v-if="asset.role" class="text-sm" data-testid="alert-asset-role">
								{{ asset.role }}
							</span>
							<n-tag
								v-for="tag of asset.tags"
								:key="tagText(tag)"
								size="tiny"
								:bordered="false"
								data-testid="alert-asset-tag"
							>
								{{ tagText(tag) }}
							</n-tag>
							<n-popover v-if="asset.notes" trigger="click" to="body" :style="{ maxWidth: '420px' }">
								<template #trigger>
									<n-button text size="tiny" type="primary">Notes</n-button>
								</template>
								<div class="text-sm whitespace-pre-wrap">{{ asset.notes }}</div>
							</n-popover>
						</template>
						<span v-else class="text-secondary text-xs">{{ matchNote(asset.match) }}</span>
					</div>

					<div v-if="details(asset)" class="text-secondary text-xs">{{ details(asset) }}</div>
				</div>

				<n-button v-if="hidden > 0" text size="tiny" type="primary" class="self-start" @click="expanded = true">
					Show {{ hidden }} more
				</n-button>
			</div>
		</template>
	</CardKV>
</template>

<script setup lang="ts">
// The criticality, role and tags of the agents behind an alert's assets (#1410), so an analyst triaging it
// sees what the host is. The backend matches each asset to an agent of the alert's own customer only.
// Shown once one asset matched an agent: alerts about users or mailboxes have none.
import type { AlertAssetContext } from "@/types/agents"
import type { ApiError } from "@/types/common"
import type { Alert } from "@/types/incidentManagement/alerts"
import axios from "axios"
import { NButton, NPopover, NTag } from "naive-ui"
import { computed, onBeforeUnmount, shallowRef, watch } from "vue"
import Api from "@/api"
import { knowledgeRoleText, matchNote, tagText } from "@/components/agents/assetContext/assetContext"
import CriticalityTag from "@/components/agents/assetContext/CriticalityTag.vue"
import CardKV from "@/components/common/cards/CardKV.vue"
import Icon from "@/components/common/Icon.vue"
import { useNavigation } from "@/composables/useNavigation"
import { getApiErrorMessage } from "@/utils"

const { alert } = defineProps<{ alert: Pick<Alert, "id" | "assets"> }>()

const LinkIcon = "carbon:launch"
const SHOWN = 5

const { routeAgent } = useNavigation()
const assets = shallowRef<AlertAssetContext[]>([])
const failure = shallowRef<string | null>(null)
const expanded = shallowRef(false)
let controller: AbortController | null = null

const shown = computed(() => (assets.value.some(asset => asset.match !== "none") ? assets.value : []))
const visible = computed(() => (expanded.value ? shown.value : shown.value.slice(0, SHOWN)))
const hidden = computed(() => shown.value.length - visible.value.length)

function details(asset: AlertAssetContext): string {
	const parts = [
		asset.owner && `Owner: ${asset.owner}`,
		asset.business_unit && `Business unit: ${asset.business_unit}`
	]
	if (asset.services.length) parts.push(`Services: ${asset.services.join(", ")}`)
	if (asset.knowledge_roles.length) {
		parts.push(`Customer Knowledge: ${asset.knowledge_roles.map(knowledgeRoleText).join(", ")}`)
	}
	return parts.filter(Boolean).join(" · ")
}

function follow(event: MouseEvent, agentId: string) {
	// Leave a modified click (new tab / window) to the browser.
	if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
	event.preventDefault()
	routeAgent(agentId).navigate()
}

async function load() {
	controller?.abort()
	controller = new AbortController()
	failure.value = null
	try {
		const res = await Api.incidentManagement.alerts.getAlertAssetContext(alert.id, controller.signal)
		assets.value = res.data.assets ?? []
	} catch (err) {
		if (axios.isCancel(err)) return
		assets.value = []
		failure.value = getApiErrorMessage(err as ApiError) || "Couldn't read the assets' context"
	}
}

watch(
	() => [alert.id, alert.assets.length],
	() => {
		expanded.value = false
		load()
	},
	{ immediate: true }
)

onBeforeUnmount(() => controller?.abort())
</script>
