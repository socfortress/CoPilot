<template>
	<div class="flex flex-col gap-4" data-testid="attack-surface-customer">
		<div>
			<n-button text size="small" data-testid="attack-surface-back" @click="emit('back')">
				<template #icon><Icon :name="BackIcon" /></template>
				Every customer
			</n-button>
		</div>

		<n-alert v-if="error" type="error" :bordered="false" data-testid="attack-surface-customer-error">{{ error }}</n-alert>
		<n-spin v-else :show="loading && !customer" class="min-h-40">
			<template v-if="customer">
				<!-- The customer: who and where it stands on the first line, then its figures in one hairline grid. Its six
				     figures and the two by severity, which take a whole row each below `lg`, leave no gap at any width. -->
				<section class="border-default bg-default overflow-hidden rounded-lg border" data-testid="attack-surface-customer-panel">
					<div class="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
						<h3 class="text-default m-0 min-w-0 truncate text-base font-semibold">
							<AttackSurfaceText :text="customer.customer_name || customer.customer_code" />
						</h3>
						<span class="text-tertiary font-mono text-xs">{{ customer.customer_code }}</span>
						<n-tag :type="state.type" size="small" round :bordered="false" data-testid="attack-surface-customer-state">
							<template #icon><Icon :name="state.icon" :size="12" /></template>
							{{ state.label }}
						</n-tag>
						<div class="ml-auto flex flex-wrap gap-2">
							<n-popconfirm
								v-if="isAdmin"
								positive-text="Scan now"
								:positive-button-props="{ disabled: !profile }"
								@positive-click="scanNow()"
							>
								<template #trigger>
									<n-button
										size="small"
										type="primary"
										:disabled="!canStart"
										:loading="starting"
										data-testid="attack-surface-scan-now"
									>
										<template #icon><Icon :name="ScanIcon" /></template>
										Scan now
									</n-button>
								</template>
								<div class="flex max-w-80 flex-col gap-2">
									<span>
										Scan this customer now, outside its windows. A customer's first scan is a small sample.
									</span>
									<n-radio-group v-model:value="profile" name="attack-surface-profile">
										<div class="flex flex-col gap-1.5">
											<n-radio v-for="option of STARTABLE_PROFILES" :key="option.value" :value="option.value">
												<span class="font-medium">{{ option.label }}</span>
												<span class="text-secondary block text-xs">{{ option.description }}</span>
											</n-radio>
										</div>
									</n-radio-group>
								</div>
							</n-popconfirm>
							<n-button size="small" secondary @click="openSettings()">
								<template #icon><Icon :name="SettingsIcon" /></template>
								{{ isAdmin ? "Configure" : "Settings" }}
							</n-button>
						</div>
					</div>
					<n-alert
						v-if="blockText"
						type="info"
						:bordered="false"
						class="border-default rounded-none! border-t"
						data-testid="attack-surface-blocked"
					>
						{{ blockText }}
					</n-alert>
					<dl class="bg-border border-default m-0 grid grid-cols-2 gap-px border-t sm:grid-cols-3 lg:grid-cols-4">
						<div
							v-for="fact of facts"
							:key="fact.key"
							class="bg-default flex min-w-0 flex-col gap-1 px-4 py-2.5"
							:data-testid="`attack-surface-customer-${fact.key}`"
						>
							<dt class="text-tertiary text-2xs font-medium tracking-[0.12em] uppercase">{{ fact.label }}</dt>
							<dd class="m-0 flex min-w-0 flex-wrap items-baseline gap-x-2 text-sm" :title="fact.title">
								<span class="text-default">{{ fact.value }}</span>
								<span v-if="fact.hint.length" class="text-tertiary text-xs">
									<span v-for="part of fact.hint" :key="part" class="inline-block">{{ part }}</span>
								</span>
							</dd>
						</div>
						<div
							class="bg-default col-span-2 flex min-w-0 flex-col gap-1 px-4 py-2.5 sm:col-span-3 lg:col-span-1"
							data-testid="attack-surface-customer-exposures"
						>
							<dt class="text-tertiary text-2xs font-medium tracking-[0.12em] uppercase">Open exposures</dt>
							<dd class="m-0">
								<AttackSurfaceSeverityTags :counts="customer.open_findings" />
							</dd>
						</div>
						<div
							class="bg-default col-span-2 flex min-w-0 flex-col gap-1 px-4 py-2.5 sm:col-span-3 lg:col-span-1"
							data-testid="attack-surface-customer-vulnerable"
						>
							<dt class="text-tertiary text-2xs font-medium tracking-[0.12em] uppercase">Vulnerable ports</dt>
							<dd class="m-0">
								<AttackSurfaceSeverityTags :counts="customer.vulnerable_ports" of="ports" none="None known" />
							</dd>
						</div>
					</dl>
				</section>

				<n-tabs
					:value="tab"
					type="line"
					animated
					display-directive="show:lazy"
					class="mt-2"
					data-testid="attack-surface-tabs"
					@update:value="selectTab"
				>
					<n-tab-pane v-for="name of TABS" :key="name" :name :tab="tabLabel(name)">
						<AttackSurfaceFixes
							v-if="name === 'fixes'"
							:customer-code
							:reload-key
							@open-service="open('service', $event)"
						/>
						<AttackSurfaceAssets
							v-else-if="name === 'assets'"
							:customer-code
							:reload-key
							@open-asset="open('asset', $event)"
						/>
						<AttackSurfaceServices
							v-else-if="name === 'services'"
							:customer-code
							:reload-key
							:certificate
							@open-service="open('service', $event)"
							@clear-certificate="clearCertificate()"
						/>
						<AttackSurfaceFindings
							v-else-if="name === 'exposures'"
							:customer-code
							:reload-key
							@open-asset="open('asset', $event)"
						/>
						<AttackSurfaceChanges
							v-else-if="name === 'changes'"
							:customer-code
							:reload-key
							@open-asset="open('asset', $event)"
						/>
						<AttackSurfaceScans
							v-else
							:customer-code
							:reload-key
							@open-scan="open('scan', $event)"
							@open-asset="open('asset', $event)"
							@changed="changed()"
						/>
					</n-tab-pane>
				</n-tabs>
			</template>
		</n-spin>

		<AttackSurfaceAssetDrawer
			:customer-code
			:asset-id="drawerId('asset')"
			@close="close()"
			@open-asset="open('asset', $event)"
			@open-service="open('service', $event)"
			@open-scan="open('scan', $event)"
			@changed="changed()"
		/>
		<AttackSurfaceServiceDrawer
			:customer-code
			:service-id="drawerId('service')"
			@close="close()"
			@open-asset="open('asset', $event)"
			@show-certificate="showCertificate"
			@changed="changed()"
		/>
		<AttackSurfaceScanDrawer
			:customer-code
			:scan-id="drawerId('scan')"
			@close="close()"
			@open-asset="open('asset', $event)"
			@changed="changed()"
		/>
	</div>
</template>

<script setup lang="ts">
import type { CustomerTab, Drawer } from "./navigation"
import type { AttackSurfaceCustomer, StartableProfile } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NPopconfirm, NRadio, NRadioGroup, NSpin, NTabPane, NTabs, NTag, useMessage } from "naive-ui"
import { computed, onBeforeMount, onBeforeUnmount, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useNavigation } from "@/composables/useNavigation"
import { useAuthStore } from "@/stores/auth"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import { BLOCK_TEXT, customerState, SCAN_STATUS_LABELS, STARTABLE_PROFILES } from "./attackSurface"
import AttackSurfaceAssetDrawer from "./AttackSurfaceAssetDrawer.vue"
import AttackSurfaceAssets from "./AttackSurfaceAssets.vue"
import AttackSurfaceChanges from "./AttackSurfaceChanges.vue"
import AttackSurfaceFindings from "./AttackSurfaceFindings.vue"
import AttackSurfaceFixes from "./AttackSurfaceFixes.vue"
import AttackSurfaceScanDrawer from "./AttackSurfaceScanDrawer.vue"
import AttackSurfaceScans from "./AttackSurfaceScans.vue"
import AttackSurfaceServiceDrawer from "./AttackSurfaceServiceDrawer.vue"
import AttackSurfaceServices from "./AttackSurfaceServices.vue"
import AttackSurfaceSeverityTags from "./AttackSurfaceSeverityTags.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText, zonedTime, zoneParts } from "./format"
import { DEFAULT_TAB, isTab, positiveId, TAB_LABELS, TABS, withDrawer, withoutDrawers, withTab } from "./navigation"

const { customerCode, runnerProblem, scanningEnabled } = defineProps<{
	customerCode: string
	runnerProblem: string | null
	/** The deployment's switch; null while unknown. */
	scanningEnabled: boolean | null
}>()
const emit = defineEmits<{ (e: "back"): void }>()

const BackIcon = "carbon:arrow-left"
const ScanIcon = "carbon:play"
const SettingsIcon = "carbon:settings"
/** While a scan is under way the customer's figures are read again this often. */
const POLL_MS = 15_000

const route = useRoute()
const router = useRouter()
const message = useMessage()
const { routeCustomer } = useNavigation()
const dFormats = useSettingsStore().dateFormat
const isAdmin = computed(() => useAuthStore().isAdmin)

const loading = ref(false)
const error = ref<string | null>(null)
const customer = ref<AttackSurfaceCustomer | null>(null)
const starting = ref(false)
const profile = ref<StartableProfile>("daily")
/** Goes up when something changed that the lists show: each reads itself again. */
const reloadKey = ref(0)
let timer: ReturnType<typeof setInterval> | null = null

const tab = computed<CustomerTab>(() => (isTab(route.query.tab) ? route.query.tab : DEFAULT_TAB))
const certificate = computed(() => {
	const value = route.query.certificate
	return typeof value === "string" && /^[0-9a-f]{64}$/.test(value) ? value : null
})
const state = computed(() => customerState(customer.value ?? { set_up: false, blocked_by: [], scanning: false }))
const blockText = computed(() => {
	const blocks = customer.value?.set_up ? customer.value.blocked_by : []
	return blocks.map(block => BLOCK_TEXT[block]).join(" ")
})
const canStart = computed(
	() => !!customer.value && customer.value.set_up && !customer.value.blocked_by.length && !runnerProblem && scanningEnabled !== false
)

const facts = computed(() => {
	const current = customer.value
	if (!current) return []
	const last = current.last_scan
	const next = current.next_window_at
	// By the customer's own clocks, which its windows are set by; the reader's are on hover.
	const opens = next ? zonedTime(next, current.timezone, dFormats.datetime) : null
	const beside = [opens?.zone, current.scanning && "a scan is under way"].filter(Boolean).join(", ")
	// `hint` is what stands beside the value, in the parts it may wrap in.
	return [
		{ key: "addresses", label: "Addresses", value: current.addresses.toLocaleString(), hint: ["in scope"] },
		{ key: "names", label: "Names", value: current.names.toLocaleString(), hint: ["in scope"] },
		{ key: "ports", label: "Open ports", value: current.open_ports.toLocaleString(), hint: onAgents(current) },
		{
			key: "candidates",
			label: "Candidates",
			value: current.candidates.toLocaleString(),
			hint: current.candidates ? ["to look at"] : []
		},
		{
			key: "last",
			label: "Last scan",
			value: last ? SCAN_STATUS_LABELS[last.status] : "Never",
			hint: last?.ended_at ? [dayjs(last.ended_at).fromNow()] : []
		},
		{
			key: "next",
			label: "Next window",
			value: opens?.text ?? "—",
			hint: zoneParts(beside),
			title: next ? `${dateText(next, dFormats.datetime)} your time` : undefined
		}
	]
})

/** "9 on 5 agents, 1 suggested". A customer none of whose ports has an agent says nothing. */
function onAgents(found: AttackSurfaceCustomer): string[] {
	const { ports_matched: known, ports_suggested: suggested, exposed_agents: agents } = found
	const parts = [
		known && `${known.toLocaleString()} on ${agents.toLocaleString()} ${agents === 1 ? "agent" : "agents"}`,
		suggested && `${suggested.toLocaleString()} suggested`
	].filter(Boolean)
	return parts.length ? [parts.join(", ")] : []
}

function tabLabel(name: CustomerTab): string {
	return TAB_LABELS[name]
}

function drawerId(drawer: Drawer): number | null {
	return positiveId(route.query[drawer])
}

function selectTab(name: CustomerTab) {
	router.replace({ query: withTab(route.query, name) })
}

function open(drawer: Drawer, id: number) {
	router.push({ query: withDrawer(route.query, drawer, id) })
}

function close() {
	router.replace({ query: withoutDrawers(route.query) })
}

function showCertificate(sha256: string) {
	router.push({ query: withTab(route.query, "services", { certificate: sha256 }) })
}

function clearCertificate() {
	const query = { ...route.query }
	delete query.certificate
	router.replace({ query })
}

function openSettings() {
	routeCustomer({ code: customerCode, tab: "Attack Surface" }).navigate()
}

async function load(quiet = false) {
	if (!quiet) loading.value = true
	try {
		const res = await Api.attackSurface.getOverview([customerCode])
		const found = res.data.customers.find(item => item.customer_code === customerCode)
		// A customer the caller can't see is left out of the overview, as one that doesn't exist.
		if (!found) {
			if (!quiet) error.value = "This customer doesn't exist, or isn't one of yours."
			return
		}
		// A scan that ended changed what the lists show: they read themselves again.
		if (customer.value?.scanning && !found.scanning) reloadKey.value++
		customer.value = found
		error.value = null
	} catch (err) {
		if (!quiet) error.value = getApiErrorMessage(err as ApiError) || "The customer couldn't be read."
	} finally {
		loading.value = false
	}
}

function changed() {
	reloadKey.value++
	void load(true)
}

async function scanNow() {
	starting.value = true
	try {
		const res = await Api.attackSurface.startScan(customerCode, profile.value)
		message.success(res.data.message)
		changed()
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The scan couldn't be started.")
	} finally {
		starting.value = false
	}
}

// Switched for the whole deployment, what blocks this customer and its next window changed.
watch(
	() => scanningEnabled,
	(_now, before) => {
		if (before !== null) void load(true)
	}
)

onBeforeMount(() => {
	void load()
	timer = setInterval(() => {
		if (document.visibilityState === "visible" && customer.value?.scanning) void load(true)
	}, POLL_MS)
})

onBeforeUnmount(() => {
	if (timer) clearInterval(timer)
})
</script>
