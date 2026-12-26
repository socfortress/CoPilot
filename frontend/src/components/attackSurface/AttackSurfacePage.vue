<template>
	<div class="flex flex-col gap-4" data-testid="attack-surface-page">
		<header class="mt-4 flex flex-wrap items-end justify-between gap-4">
			<div class="flex min-w-0 grow basis-96 flex-col gap-1.5">
				<h2 class="m-0 text-xl leading-none font-semibold">Attack Surface</h2>
				<p class="text-secondary m-0 max-w-2xl text-sm">
					What each customer exposes to the internet: the addresses and names found from what was declared as the
					customer's, the ports that answer, what answers on them, and what needs attention.
				</p>
			</div>
			<div class="flex max-w-full min-w-0 flex-wrap items-center gap-x-4 gap-y-2">
				<span v-if="versions" class="text-tertiary font-mono text-xs" data-testid="attack-surface-runner-version">
					{{ versions }}
				</span>
				<div
					v-if="global"
					class="border-default flex items-center gap-2 rounded-md border px-2.5 py-1"
					data-testid="attack-surface-deployment-switch"
				>
					<span class="text-secondary text-xs">Scanning for this CoPilot</span>
					<n-tag size="small" round :bordered="false" :type="global.scanning_enabled ? 'success' : 'default'">
						<template #icon>
							<Icon :name="global.scanning_enabled ? OnIcon : OffIcon" :size="12" />
						</template>
						{{ global.scanning_enabled ? "On" : "Off" }}
					</n-tag>
					<n-popconfirm
						v-if="isAdmin"
						:positive-text="global.scanning_enabled ? 'Switch off' : 'Switch on'"
						@positive-click="switchDeployment()"
					>
						<template #trigger>
							<n-button size="tiny" secondary :loading="switching" data-testid="attack-surface-deployment-toggle">
								{{ global.scanning_enabled ? "Switch off" : "Switch on" }}
							</n-button>
						</template>
						<span class="block max-w-72">
							<template v-if="global.scanning_enabled">
								No customer is scanned while it is off, and scans under way stop within a minute.
							</template>
							<template v-else>
								Customers whose scanning is switched on, with their approval confirmed, are scanned in their
								windows.
							</template>
						</span>
					</n-popconfirm>
				</div>
			</div>
		</header>

		<n-alert v-if="runnerProblem" type="warning" :bordered="false" data-testid="attack-surface-runner-problem">
			{{ runnerProblem }} Scans wait until copilot-easm answers.
		</n-alert>
		<n-alert
			v-for="warning of runnerWarnings"
			:key="warning.code"
			type="warning"
			:bordered="false"
			data-testid="attack-surface-runner-warning"
		>
			{{ warning.text ?? warning.code }}
		</n-alert>

		<AttackSurfaceCustomerView
			v-if="customerCode"
			:key="customerCode"
			:customer-code
			:runner-problem
			:scanning-enabled="global?.scanning_enabled ?? null"
			@back="showOverview()"
		/>
		<template v-else>
			<n-tabs :value="view" type="line" data-testid="attack-surface-views" @update:value="selectView">
				<n-tab v-for="name of VIEWS" :key="name" :name>{{ VIEW_LABELS[name] }}</n-tab>
			</n-tabs>
			<AttackSurfaceOverview
				v-if="view === 'customers'"
				:scanning-enabled="global?.scanning_enabled ?? null"
				@open="openCustomer"
			/>
		</template>
		<!-- Kept while one of its ports is open: Back then leads to the row that led there. -->
		<KeepAlive>
			<AttackSurfaceFixes v-if="!customerCode && view === 'fixes'" @open-service="openPort" />
		</KeepAlive>

		<footer class="text-tertiary border-default mt-2 border-t pt-3 text-xs" data-testid="attack-surface-nmap-notice">
			Port scanning by the Nmap Security Scanner,
			<a href="https://nmap.org" target="_blank" rel="noopener noreferrer" class="text-secondary underline">
				https://nmap.org
			</a>
		</footer>
	</div>
</template>

<script setup lang="ts">
import type { EveryoneView } from "./navigation"
import type { AttackSurfaceGlobalResponse, AttackSurfaceRunnerResponse } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NPopconfirm, NTab, NTabs, NTag, useMessage } from "naive-ui"
import { computed, onBeforeMount, ref } from "vue"
import { useRoute, useRouter } from "vue-router"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useRouteQueryParam } from "@/composables/useNavigation"
import { useAuthStore } from "@/stores/auth"
import { getApiErrorMessage } from "@/utils"
import AttackSurfaceCustomerView from "./AttackSurfaceCustomerView.vue"
import AttackSurfaceFixes from "./AttackSurfaceFixes.vue"
import AttackSurfaceOverview from "./AttackSurfaceOverview.vue"
import { CUSTOMER_KEYS, DEFAULT_VIEW, isView, VIEW_LABELS, VIEWS, withDrawer, withView } from "./navigation"

const OnIcon = "carbon:checkmark-filled"
const OffIcon = "carbon:pause-outline"

const route = useRoute()
const router = useRouter()
const message = useMessage()
const isAdmin = computed(() => useAuthStore().isAdmin)

// The customer, its tab and what is open over it live in the URL, so a view can be linked and survives a
// reload. Opening the customer is a new place (push); the button back to the list replaces it.
const customerQuery = useRouteQueryParam("customer")
const customerCode = computed(() => customerQuery.value || null)
const view = computed<EveryoneView>(() => (isView(route.query.view) ? route.query.view : DEFAULT_VIEW))

const runner = ref<AttackSurfaceRunnerResponse | null>(null)
const global = ref<AttackSurfaceGlobalResponse | null>(null)
const switching = ref(false)

const runnerProblem = computed(() => runner.value?.problem ?? null)
const runnerWarnings = computed(() => runner.value?.runner?.warnings ?? [])
const versions = computed(() => {
	const said = runner.value?.runner
	if (!said) return ""
	return [said.runner_version && `copilot-easm ${said.runner_version}`, said.nmap_version && `Nmap ${said.nmap_version}`]
		.filter(Boolean)
		.join(" · ")
})

function openCustomer(code: string) {
	router.push({ query: { customer: code } })
}

function selectView(name: EveryoneView) {
	router.replace({ query: withView(route.query, name) })
}

/** A port from the list of every customer: over its customer, and Back leads to the list again. */
function openPort(serviceId: number, code: string) {
	router.push({ query: { ...withDrawer(route.query, "service", serviceId), customer: code } })
}

function showOverview() {
	const query = { ...route.query }
	for (const key of CUSTOMER_KEYS) delete query[key]
	router.replace({ query })
}

async function load() {
	const [runnerAnswer, globalAnswer] = await Promise.allSettled([Api.attackSurface.getRunner(), Api.attackSurface.getGlobal()])
	if (runnerAnswer.status === "fulfilled") runner.value = runnerAnswer.value.data
	if (globalAnswer.status === "fulfilled") global.value = globalAnswer.value.data
}

async function switchDeployment() {
	if (!global.value) return
	switching.value = true
	try {
		const res = await Api.attackSurface.setGlobal(!global.value.scanning_enabled)
		global.value = res.data
		message.success(res.data.message)
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The switch couldn't be changed.")
	} finally {
		switching.value = false
	}
}

onBeforeMount(() => {
	void load()
})
</script>
