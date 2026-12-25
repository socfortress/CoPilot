<template>
	<div class="flex flex-col gap-3 pt-2" data-testid="attack-surface-services">
		<div class="flex flex-wrap items-center gap-2">
			<n-radio-group v-model:value="state" size="small" aria-label="State">
				<n-radio-button value="open">Open</n-radio-button>
				<n-radio-button value="gone">Closed</n-radio-button>
			</n-radio-group>
			<n-select v-model:value="transport" :options="TRANSPORT_OPTIONS" size="small" class="w-36!" aria-label="Transport" />
			<n-select
				v-model:value="agent"
				:options="AGENT_FILTER_OPTIONS"
				size="small"
				class="w-42!"
				aria-label="Agent"
				data-testid="attack-surface-services-agent"
			/>
			<n-select
				v-model:value="vulnerable"
				:options="VULNERABLE_FILTER_OPTIONS"
				size="small"
				class="w-42!"
				aria-label="Vulnerabilities"
				data-testid="attack-surface-services-vulnerable"
			/>
			<n-input
				v-model:value="portsInput"
				clearable
				size="small"
				placeholder="Ports, like 22 3389"
				class="w-42!"
				aria-label="Ports"
				:status="portsProblem ? 'error' : undefined"
				data-testid="attack-surface-services-ports"
			/>
			<!-- One line together, so the order never stands alone on the next. -->
			<div class="flex min-w-0 grow basis-108 flex-wrap items-center gap-2">
				<n-input
					v-model:value="search"
					clearable
					size="small"
					placeholder="Product, agent or CVE"
					class="max-w-60! grow basis-44"
					aria-label="Search by service, product, address, agent, software or CVE"
				>
					<template #prefix><Icon :name="SearchIcon" :size="14" /></template>
				</n-input>
				<n-select
					v-model:value="sort"
					:options="SORT_OPTIONS"
					size="small"
					class="w-52! sm:ml-auto"
					aria-label="Order"
					data-testid="attack-surface-services-sort"
				/>
			</div>
		</div>
		<div v-if="certificate" class="flex flex-wrap items-center gap-2 text-xs" data-testid="attack-surface-services-certificate">
			<span class="text-secondary">Ports that show the certificate</span>
			<n-tag size="small" round closable @close="emit('clear-certificate')">
				<span class="font-mono">{{ certificate.slice(0, 16) }}…</span>
			</n-tag>
		</div>

		<n-alert v-if="portsProblem" type="warning" :bordered="false">Type port numbers from 1 to 65535.</n-alert>
		<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>

		<section class="border-default bg-default overflow-hidden rounded-lg border" :aria-busy="loading">
			<header class="bg-secondary border-default flex flex-wrap items-baseline justify-between gap-2 border-b px-4 py-2">
				<span :class="SECTION_LABEL">{{ state === "open" ? "Open ports" : "Closed ports" }}</span>
				<span class="text-secondary text-2xs font-mono tabular-nums">
					{{ total.toLocaleString() }} {{ total === 1 ? "port" : "ports" }}
				</span>
			</header>
			<div class="text-tertiary hidden items-center gap-4 px-4 py-2 xl:grid" :class="COLUMNS">
				<span :class="HEAD">Asset</span>
				<span :class="HEAD">Port</span>
				<span :class="HEAD">What answers</span>
				<span :class="HEAD">Agent</span>
				<span :class="HEAD">Vulnerabilities</span>
				<span :class="HEAD">Certificate</span>
				<span :class="HEAD">{{ state === "open" ? "Open since" : "Closed since" }}</span>
			</div>
			<div v-if="loading && !services.length" class="flex flex-col gap-2 p-3">
				<n-skeleton v-for="n of 4" :key="n" :height="40" :sharp="false" class="rounded-md" />
			</div>
			<n-empty v-else-if="!services.length && !error" :description="emptyText" class="py-10" />
			<div v-else class="divide-border border-default flex flex-col divide-y border-t">
				<button
					v-for="service of services"
					:key="service.id"
					type="button"
					class="hover:bg-secondary/50 flex w-full flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-2.5 text-left transition-colors xl:grid"
					:class="COLUMNS_ROW"
					:data-testid="`attack-surface-service-${service.id}`"
					@click="emit('open-service', service.id)"
				>
					<span class="text-default min-w-0 font-mono text-sm break-all"><AttackSurfaceText :text="service.asset.value" /></span>
					<span class="text-default font-mono text-sm tabular-nums">{{ portText(service) }}</span>
					<span class="flex min-w-0 basis-full flex-wrap items-center gap-1.5 text-sm">
						<span v-if="serviceText(service)" class="text-default min-w-0 break-words">
							<AttackSurfaceText :text="serviceText(service)" />
						</span>
						<span v-else class="text-tertiary text-xs">Not recognised</span>
						<n-tag v-if="isGuess(service)" size="tiny" round :bordered="false" title="Named only by its port's number">
							guess
						</n-tag>
					</span>
					<span class="min-w-0 items-center gap-1.5 text-sm" :class="service.agents.length ? 'flex' : 'hidden xl:flex'">
						<template v-if="service.agents.length">
							<span class="text-tertiary shrink-0 text-xs xl:hidden">Agent</span>
							<AttackSurfaceAgentNames :matches="service.agents" />
						</template>
						<span v-else class="text-tertiary text-xs">—</span>
					</span>
					<span class="min-w-0 items-center gap-1.5" :class="service.vulnerable ? 'flex' : 'hidden xl:flex'">
						<template v-if="service.vulnerable">
							<span class="text-tertiary shrink-0 text-xs xl:hidden">Vulnerabilities</span>
							<AttackSurfaceVulnerable :service />
						</template>
						<span v-else class="text-tertiary text-xs" :title="noAgentText(service.agents)">—</span>
					</span>
					<span
						class="min-w-0 flex-wrap items-center gap-1.5 text-xs"
						:class="service.tls_not_after ? 'flex' : 'hidden xl:flex'"
					>
						<template v-if="service.tls_not_after">
							<n-tag
								v-if="certificateState(service.tls_not_after) !== 'valid'"
								size="tiny"
								round
								:bordered="false"
								:type="certificateState(service.tls_not_after) === 'expired' ? 'error' : 'warning'"
							>
								{{ certificateState(service.tls_not_after) === "expired" ? "expired" : "expiring" }}
							</n-tag>
							<span class="text-secondary">
								<span class="text-tertiary xl:hidden">Certificate until</span>
								{{ dateText(service.tls_not_after, dFormats.date) }}
							</span>
						</template>
						<span v-else class="text-tertiary">—</span>
					</span>
					<span class="text-tertiary text-xs" :title="dateText(since(service), dFormats.datetime)">
						<span class="xl:hidden">{{ state === "open" ? "Opened" : "Closed" }}</span>
						{{ dayjs(since(service)).fromNow() }}
					</span>
				</button>
			</div>
			<div v-if="total > PAGE_SIZE" class="border-default flex justify-end border-t px-4 py-2">
				<n-pagination v-model:page="page" :page-size="PAGE_SIZE" :item-count="total" size="small" />
			</div>
		</section>
	</div>
</template>

<script setup lang="ts">
import type {
	AgentFilter,
	AttackSurfaceService,
	ServiceQuery,
	ServiceState,
	Transport,
	VulnerableFilter
} from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { watchDebounced } from "@vueuse/core"
import { NAlert, NEmpty, NInput, NPagination, NRadioButton, NRadioGroup, NSelect, NSkeleton, NTag } from "naive-ui"
import { computed, onBeforeMount, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import { AGENT_FILTER_OPTIONS } from "./agents"
import { certificateState, isGuess, parsePorts, portText, serviceText } from "./attackSurface"
import AttackSurfaceAgentNames from "./AttackSurfaceAgentNames.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import AttackSurfaceVulnerable from "./AttackSurfaceVulnerable.vue"
import { dateText } from "./format"
import { asksForKnown, noAgentText, VULNERABLE_FILTER_OPTIONS } from "./software"
import { useLatest } from "./useLatest"

const { customerCode, reloadKey, certificate } = defineProps<{
	customerCode: string
	reloadKey: number
	/** Only the ports that show this certificate (its SHA-256). */
	certificate: string | null
}>()
const emit = defineEmits<{
	(e: "open-service", serviceId: number): void
	(e: "clear-certificate"): void
}>()

const SearchIcon = "carbon:search"
const HEAD = "text-2xs font-medium tracking-[0.12em] uppercase"
const COLUMNS =
	"grid-cols-[minmax(8.25rem,1.3fr)_5rem_minmax(0,1.6fr)_minmax(0,1.3fr)_minmax(0,1.5fr)_minmax(0,0.9fr)_minmax(0,0.8fr)]"
// Below the breakpoint a row is lines of words, wrapping: the address and port share the first.
const COLUMNS_ROW =
	"xl:grid-cols-[minmax(8.25rem,1.3fr)_5rem_minmax(0,1.6fr)_minmax(0,1.3fr)_minmax(0,1.5fr)_minmax(0,0.9fr)_minmax(0,0.8fr)]"
const PAGE_SIZE = 50
const TRANSPORT_OPTIONS: { label: string; value: Transport | "any" }[] = [
	{ label: "TCP and UDP", value: "any" },
	{ label: "TCP", value: "tcp" },
	{ label: "UDP", value: "udp" }
]
const SORT_OPTIONS: { label: string; value: NonNullable<ServiceQuery["sort"]> }[] = [
	{ label: "By port", value: "port" },
	{ label: "Newest first", value: "newest" },
	{ label: "Likeliest exploited first", value: "vulnerability" },
	{ label: "Certificate expiring first", value: "certificate" }
]

const dFormats = useSettingsStore().dateFormat
const latest = useLatest()

const loading = ref(false)
const error = ref<string | null>(null)
const services = ref<AttackSurfaceService[]>([])
const total = ref(0)
const page = ref(1)
const state = ref<ServiceState>("open")
const transport = ref<Transport | "any">("any")
const agent = ref<AgentFilter | "any">("any")
const vulnerable = ref<VulnerableFilter | "all">("all")
const portsInput = ref("")
const search = ref("")
const sort = ref<NonNullable<ServiceQuery["sort"]>>(certificate ? "certificate" : "port")

const ports = computed(() => parsePorts(portsInput.value))
const portsProblem = computed(() => ports.value === null)

const emptyText = computed(() => {
	if (asksForKnown(vulnerable.value, search.value)) {
		return "No port is known to match. CoPilot can't tell for one without a confirmed agent, or whose software it doesn't know."
	}
	const picked = transport.value !== "any" || agent.value !== "any" || vulnerable.value !== "all"
	if (picked || search.value.trim() || portsInput.value.trim() || certificate) return "No port matches the filters"
	return state.value === "open" ? "No open port found yet" : "No port has closed"
})

function since(service: AttackSurfaceService): string {
	return (state.value === "gone" && service.gone_at) || service.first_seen_at
}

async function load() {
	if (portsProblem.value) return
	loading.value = true
	try {
		const query: ServiceQuery = {
			customer_codes: [customerCode],
			state: state.value,
			transport: transport.value === "any" ? undefined : transport.value,
			port: ports.value ?? [],
			certificate: certificate ?? undefined,
			agent: agent.value === "any" ? undefined : [agent.value],
			vulnerable: vulnerable.value === "all" ? undefined : vulnerable.value,
			q: search.value.trim(),
			sort: sort.value,
			limit: PAGE_SIZE,
			offset: (page.value - 1) * PAGE_SIZE
		}
		const res = await latest.run(signal => Api.attackSurface.getServices(query, signal))
		if (!res) return
		services.value = res.data.services
		total.value = res.data.total
		error.value = null
		// The page can be gone, once its last port no longer matches.
		page.value = Math.min(page.value, Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
	} catch (err) {
		error.value = getApiErrorMessage(err as ApiError) || "The services couldn't be read."
	} finally {
		if (!latest.busy()) loading.value = false
	}
}

function reload() {
	if (page.value === 1) void load()
	else page.value = 1
}

watch([state, transport, agent, vulnerable, sort, () => certificate], reload)
watchDebounced([search, portsInput], reload, { debounce: 300 })
watch(page, () => void load())
watch(
	() => reloadKey,
	() => void load()
)

onBeforeMount(() => {
	void load()
})
</script>
