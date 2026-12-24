<template>
	<n-card v-if="services.length || failure" size="small" data-testid="agent-exposure-card">
		<template #header>
			<div class="flex items-center gap-2">
				<Icon :name="ExposureIcon" :size="16" />
				<span>Exposed to the internet</span>
			</div>
		</template>

		<n-alert v-if="failure" type="error" :bordered="false" data-testid="agent-exposure-failure">
			<div class="flex flex-wrap items-center justify-between gap-3">
				<span>{{ failure }}</span>
				<n-button size="small" @click="load()">Try again</n-button>
			</div>
		</n-alert>

		<div v-else class="flex flex-col gap-3">
			<p class="m-0 text-sm" data-testid="agent-exposure-summary">{{ summary }}</p>
			<ul
				class="border-default divide-border m-0 flex list-none flex-col divide-y overflow-hidden rounded-lg border p-0"
			>
				<li v-for="service of services" :key="service.id">
					<RouterLink
						:to="routeOf(service)"
						class="hover:bg-secondary/50 flex flex-wrap items-center gap-x-4 gap-y-1.5 px-3 py-2 text-sm no-underline transition-colors"
						:data-testid="`agent-exposure-service-${service.id}`"
					>
						<span class="text-default font-mono break-all">
							<AttackSurfaceText :text="service.asset.value" />
						</span>
						<span class="text-default font-mono tabular-nums">{{ portText(service) }}</span>
						<span class="text-secondary min-w-0 break-words">
							<AttackSurfaceText v-if="serviceText(service)" :text="serviceText(service)" />
							<template v-else>Not recognised</template>
						</span>
						<n-tag v-if="isSuggested(service)" size="tiny" round :bordered="false">suggested</n-tag>
						<AttackSurfaceSeverityTags
							v-if="totalOf(service.open_findings)"
							class="ml-auto"
							:counts="service.open_findings"
						/>
					</RouterLink>
				</li>
			</ul>
			<span v-if="total > services.length" class="text-secondary text-xs">
				These are the first {{ services.length }} of {{ total.toLocaleString() }}.
			</span>
		</div>
	</n-card>
</template>

<script setup lang="ts">
// Where the internet reaches an agent (#1468): the open ports that external scans found and that it answers on, or
// could. Nothing is shown for an agent they don't reach.
import type { Agent } from "@/types/agents"
import type { AttackSurfaceService } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NCard, NTag } from "naive-ui"
import { computed, ref, watch } from "vue"
import { RouterLink } from "vue-router"
import Api from "@/api"
import { sameAgent } from "@/components/attackSurface/agents"
import { portText, serviceText, totalOf } from "@/components/attackSurface/attackSurface"
import AttackSurfaceSeverityTags from "@/components/attackSurface/AttackSurfaceSeverityTags.vue"
import AttackSurfaceText from "@/components/attackSurface/AttackSurfaceText.vue"
import { useLatest } from "@/components/attackSurface/useLatest"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"

const { agent } = defineProps<{ agent: Pick<Agent, "agent_id" | "customer_code" | "hostname"> }>()

const ExposureIcon = "carbon:earth"
const LIMIT = 50

const latest = useLatest()
const services = ref<AttackSurfaceService[]>([])
const total = ref(0)
const failure = ref<string | null>(null)

/** Whether nobody has confirmed that this agent is behind the port. */
function isSuggested(service: AttackSurfaceService): boolean {
	return !service.agents.some(match => match.state === "matched" && sameAgent(match.agent, agent))
}

const summary = computed(() => {
	const known = services.value.filter(service => !isSuggested(service)).length
	if (!known) return "External scans found open ports that this agent could be behind. Nobody has confirmed it yet."
	return "External scans found this agent behind these open ports."
})

function routeOf(service: AttackSurfaceService) {
	return {
		name: "AttackSurface",
		query: { customer: service.customer_code, tab: "services", service: String(service.id) }
	}
}

async function load() {
	failure.value = null
	if (!agent.customer_code) {
		services.value = []
		return
	}
	const query = {
		state: "open" as const,
		customer_codes: [agent.customer_code],
		agent_id: agent.agent_id,
		hostname: agent.hostname,
		limit: LIMIT
	}
	try {
		const res = await latest.run(signal => Api.attackSurface.getServices(query, signal))
		if (!res) return
		services.value = res.data.services
		total.value = res.data.total
	} catch (err) {
		services.value = []
		failure.value =
			getApiErrorMessage(err as ApiError) || "Whether the internet reaches this agent couldn't be read."
	}
}

watch(() => [agent.agent_id, agent.customer_code, agent.hostname], load, { immediate: true })
</script>
