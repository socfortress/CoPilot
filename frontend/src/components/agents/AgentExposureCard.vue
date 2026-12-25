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
				<li v-for="{ service, match, listed, missing } of rows" :key="service.id">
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
						<n-tag v-if="!match" size="tiny" round :bordered="false">suggested</n-tag>
						<span v-if="totalOf(service.open_findings)" class="flex items-center gap-1.5 sm:ml-auto">
							<span class="text-tertiary text-xs">Exposures</span>
							<AttackSurfaceSeverityTags :counts="service.open_findings" />
						</span>
						<span
							v-if="match"
							class="flex basis-full flex-wrap items-center gap-x-3 gap-y-1 text-xs"
							:data-testid="`agent-exposure-vulnerable-${service.id}`"
						>
							<span class="text-tertiary">Vulnerabilities</span>
							<span
								v-for="software of listed"
								:key="software.id ?? 0"
								class="flex min-w-0 flex-wrap items-center gap-1.5"
							>
								<AttackSurfaceText class="text-secondary min-w-0 break-words" :text="software.name" />
								<AttackSurfaceSeverityTags
									:counts="software.vulnerabilities"
									of="vulnerabilities"
									:room="2"
								/>
							</span>
							<span v-if="!listed.length && !missing" class="text-secondary">None listed</span>
							<span v-if="missing" :class="listed.length ? 'text-tertiary' : 'text-secondary'">
								{{ listed.length ? "Rest not known" : "Not known" }}: {{ missing }}
							</span>
						</span>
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
// could, and what Wazuh lists as vulnerable in its software there. Nothing is shown for an agent they don't reach.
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
import { byUrgency, unknownText } from "@/components/attackSurface/software"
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

/** Each port with what makes this agent count there, null while it is only suggested, its software that is vulnerable, and
 * why that may not be all. */
const rows = computed(() =>
	services.value.map(service => {
		const match = service.agents.find(one => one.state === "matched" && sameAgent(one.agent, agent)) ?? null
		const listed = match?.software.filter(one => totalOf(one.vulnerabilities)).sort(byUrgency) ?? []
		return { service, match, listed, missing: match ? unknownText([match]) : "" }
	})
)

const summary = computed(() =>
	rows.value.some(row => row.match)
		? "External scans found this agent behind these open ports."
		: "External scans found open ports that this agent could be behind. Nobody has confirmed it yet."
)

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
		sort: "vulnerability" as const,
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
