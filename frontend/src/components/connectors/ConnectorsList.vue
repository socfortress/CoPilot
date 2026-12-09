<template>
	<div ref="rootRef" class="connectors-page flex flex-col gap-5">
		<div class="flex flex-wrap items-center justify-between gap-3">
			<p class="text-secondary">Connect CoPilot to the services it reads from and acts through.</p>
			<n-input
				v-model:value="query"
				clearable
				placeholder="Search connectors"
				class="max-w-72!"
				:input-props="{ 'aria-label': 'Search connectors' }"
				data-testid="connectors-search"
			>
				<template #prefix>
					<Icon name="carbon:search" />
				</template>
			</n-input>
		</div>

		<div
			class="flex flex-wrap items-center gap-2"
			role="group"
			aria-label="Show connectors by state"
			data-testid="connectors-filters"
		>
			<n-button
				v-for="option of filterOptions"
				:key="option.key"
				round
				size="small"
				:type="option.active ? 'primary' : 'default'"
				:secondary="option.active"
				:aria-pressed="option.active"
				:data-filter="option.key"
				@click="pickState(option.state)"
			>
				<template v-if="option.icon" #icon>
					<Icon :name="option.icon" />
				</template>
				{{ option.label }}
				<span class="ml-1.5 font-mono font-semibold">{{ option.count }}</span>
			</n-button>
		</div>

		<n-spin :show="loadingConnectors">
			<div class="flex min-h-52 flex-col gap-8">
				<section
					v-for="group of groups"
					:key="group.section.id"
					:aria-labelledby="`connectors-section-${group.section.id}`"
					:data-section="group.section.id"
				>
					<div class="mb-3 flex flex-wrap items-end justify-between gap-x-4 gap-y-1">
						<div>
							<h2 :id="`connectors-section-${group.section.id}`" class="text-lg font-semibold">
								{{ group.section.title }}
							</h2>
							<p class="text-secondary text-sm">{{ group.section.description }}</p>
						</div>
						<span class="text-secondary text-sm" data-testid="section-count">
							{{ group.verified }} of {{ group.total }} verified
						</span>
					</div>

					<div class="connectors-grid">
						<ConnectorItem
							v-for="item of group.items"
							:key="item.connector.id"
							:connector="item.connector"
							:highlighted="item.name === focusedName"
							class="item-appear item-appear-bottom item-appear-005"
							@verified="getConnectors()"
							@updated="getConnectors()"
						/>
					</div>
				</section>

				<n-empty
					v-if="!loadingConnectors && !groups.length"
					:description="connectorsList.length ? 'No connector matches' : 'No connectors found'"
					class="h-48 justify-center"
				>
					<template v-if="filtered" #extra>
						<n-button size="small" data-testid="connectors-clear" @click="clearFilters()">
							Show all
						</n-button>
					</template>
				</n-empty>
			</div>
		</n-spin>
	</div>
</template>

<script setup lang="ts">
import type { ConnectorState } from "./catalog"
import type { ApiError } from "@/types/common"
import type { Connector } from "@/types/connectors"
import { NButton, NEmpty, NInput, NSpin, useMessage } from "naive-ui"
import { computed, inject, nextTick, onBeforeMount, onBeforeUnmount, ref, watch } from "vue"
import { routeLocationKey } from "vue-router"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"
import { CONNECTOR_STATE_ORDER, CONNECTOR_STATES, groupConnectors, stateCounts } from "./catalog"
import ConnectorItem from "./ConnectorItem.vue"

// How long the card a deep link points at stays highlighted.
const HIGHLIGHT_MS = 6000

const message = useMessage()
// Read without useRoute(), so the list also renders where no router is installed.
const route = inject(routeLocationKey, null)
const rootRef = ref<HTMLElement | null>(null)
const loadingConnectors = ref(false)
const connectorsList = ref<Connector[]>([])
const query = ref<string | null>("")
const stateFilter = ref<ConnectorState | null>(null)
const focusedName = ref<string | null>(null)
let highlightTimer: ReturnType<typeof setTimeout> | undefined

const groups = computed(() =>
	groupConnectors(connectorsList.value, { state: stateFilter.value, query: query.value ?? "" })
)
const filtered = computed(() => !!stateFilter.value || !!query.value?.trim())

const filterOptions = computed(() => {
	const counts = stateCounts(connectorsList.value)
	return [
		{
			key: "all",
			state: null,
			label: "All",
			icon: "",
			count: connectorsList.value.length,
			active: !stateFilter.value
		},
		...CONNECTOR_STATE_ORDER.map(state => ({
			key: state,
			state,
			label: CONNECTOR_STATES[state].label,
			icon: CONNECTOR_STATES[state].icon,
			count: counts[state],
			active: stateFilter.value === state
		}))
	]
})

function pickState(state: ConnectorState | null) {
	// A second click on the active state shows everything again.
	stateFilter.value = state && stateFilter.value === state ? null : state
}

function clearFilters() {
	stateFilter.value = null
	query.value = ""
}

function firstValue(value: unknown): string {
	const first = Array.isArray(value) ? value[0] : value
	return typeof first === "string" ? first.trim() : ""
}

function findElement(attribute: "data-connector" | "data-section", value: string): HTMLElement | null {
	const elements = rootRef.value?.querySelectorAll<HTMLElement>(`[${attribute}]`) ?? []
	return [...elements].find(element => element.getAttribute(attribute) === value) ?? null
}

function reveal(element: HTMLElement | null) {
	if (element && typeof element.scrollIntoView === "function") {
		element.scrollIntoView({ block: "center", behavior: "smooth" })
	}
}

/** `?connector=Talon` scrolls to that card and highlights it; `?section=core` scrolls to the section. */
async function followDeepLink() {
	if (!connectorsList.value.length) return
	const wanted = firstValue(route?.query.connector).toLowerCase()
	const section = firstValue(route?.query.section)
	if (!wanted && !section) return

	// What the link points at must be on the page, whatever was being filtered.
	clearFilters()

	if (wanted) {
		const match = connectorsList.value.find(connector => connector.connector_name.toLowerCase() === wanted)
		if (!match) return
		focusedName.value = match.connector_name
		clearTimeout(highlightTimer)
		highlightTimer = setTimeout(() => {
			if (focusedName.value === match.connector_name) focusedName.value = null
		}, HIGHLIGHT_MS)
		await nextTick()
		reveal(findElement("data-connector", match.connector_name))
		return
	}

	await nextTick()
	reveal(findElement("data-section", section))
}

watch(() => [route?.query.connector, route?.query.section], followDeepLink)

function getConnectors() {
	loadingConnectors.value = true

	Api.connectors
		.getAll()
		.then(res => {
			if (res.data.success) {
				const first = !connectorsList.value.length
				connectorsList.value = res.data?.connectors || []
				// The first load is when a deep link can be followed; later reloads keep the page where it is.
				if (first) followDeepLink()
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loadingConnectors.value = false
		})
}

onBeforeMount(() => {
	getConnectors()
})

onBeforeUnmount(() => {
	clearTimeout(highlightTimer)
})
</script>

<style lang="scss" scoped>
.connectors-grid {
	display: grid;
	gap: 12px;
	// As many columns as fit: three on a wide page, two on a medium one, one when narrow. `min(100%, …)` keeps a
	// single column from overflowing a screen narrower than the minimum.
	grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr));
}
</style>
