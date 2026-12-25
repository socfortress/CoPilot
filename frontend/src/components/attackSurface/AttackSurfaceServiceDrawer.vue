<template>
	<n-drawer
		:show="serviceId !== null"
		:width="WIDTH"
		placement="right"
		:auto-focus="false"
		@update:show="(open: boolean) => !open && emit('close')"
	>
		<n-drawer-content closable :native-scrollbar="false" :body-content-style="{ padding: '16px 20px' }">
			<template #header>
				<div class="flex min-w-0 flex-col gap-1" data-testid="attack-surface-service-drawer">
					<span class="text-default flex min-w-0 flex-wrap items-baseline gap-x-2 text-base">
						<span class="font-mono tabular-nums">{{ service ? portText(service) : "" }}</span>
						<span v-if="service" class="text-tertiary text-sm">on</span>
						<AttackSurfaceText v-if="service" class="min-w-0 font-mono text-sm break-all" :text="service.asset.value" />
					</span>
					<span v-if="service" class="flex flex-wrap items-center gap-1.5">
						<n-tag :type="service.state === 'open' ? 'info' : 'default'" size="tiny" round :bordered="false">
							{{ service.state === "open" ? "Open" : "Closed" }}
						</n-tag>
						<n-tag v-if="isGuess(service)" size="tiny" round :bordered="false">guess</n-tag>
						<n-tag v-if="service.tunnel === 'ssl'" size="tiny" round :bordered="false">TLS</n-tag>
					</span>
				</div>
			</template>

			<n-alert v-if="error" type="error" :bordered="false" class="mb-4" data-testid="attack-surface-service-error">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<span>{{ error }}</span>
					<n-button size="small" :loading @click="load()">Try again</n-button>
				</div>
			</n-alert>
			<n-spin v-if="service || !error" :show="loading && !service" class="min-h-40">
				<div v-if="service" class="flex flex-col gap-5">
					<section class="flex flex-col gap-2">
						<span :class="SECTION_LABEL">What answers</span>
						<div class="flex flex-wrap items-center gap-2">
							<span v-if="serviceText(service)" class="text-default text-base break-words" data-testid="attack-surface-service-name">
								<AttackSurfaceText :text="serviceText(service)" />
							</span>
							<span v-else class="text-tertiary text-sm">Not recognised</span>
							<n-button size="tiny" secondary class="ml-auto" data-testid="attack-surface-service-asset" @click="emit('open-asset', service.asset.id)">
								<template #icon><Icon :name="KIND_ICONS[service.asset.kind]" :size="12" /></template>
								Open the {{ service.asset.kind === "ip" ? "address" : "name" }}
							</n-button>
						</div>
						<span class="text-tertiary text-xs">{{ seenText }}</span>
					</section>

					<AttackSurfaceFacts v-if="identity.length" :facts="identity" />

					<AttackSurfaceAgents v-if="hasAgents" :service :asset :saving :say />
					<n-button v-if="hasAgents && assetFailed" text size="tiny" type="primary" class="self-start" @click="loadAsset(service.asset.id)">
						What people said about its agents couldn't be read. Try again
					</n-button>
					<AttackSurfaceSoftware v-if="service.agents.length" :service />

					<section v-if="findings.length" class="flex flex-col gap-2" data-testid="attack-surface-service-findings">
						<span :class="SECTION_LABEL">Open exposures on this port</span>
						<div class="flex flex-wrap gap-1.5">
							<n-tag
								v-for="finding of findings"
								:key="finding.id"
								:type="SEVERITY_TAGS[finding.severity]"
								size="small"
								round
								:bordered="false"
							>
								{{ SEVERITY_LABELS[finding.severity] }}: {{ finding.title }}
							</n-tag>
						</div>
					</section>

					<section v-if="hasCertificate(service)" class="flex flex-col gap-2" data-testid="attack-surface-service-certificate">
						<div class="flex flex-wrap items-center gap-2">
							<span :class="SECTION_LABEL">Certificate</span>
							<n-tag v-if="expiry" :type="expiry.type" size="tiny" round :bordered="false">{{ expiry.text }}</n-tag>
							<n-button
								v-if="service.tls_cert_sha256"
								size="tiny"
								secondary
								class="ml-auto"
								data-testid="attack-surface-service-same-certificate"
								@click="emit('show-certificate', service.tls_cert_sha256)"
							>
								<template #icon><Icon :name="CertificateIcon" :size="12" /></template>
								Every port showing it
							</n-button>
						</div>
						<span v-if="validity" class="text-secondary text-xs">{{ validity }}</span>
						<AttackSurfaceFacts :facts="certificate" />
					</section>

					<section v-if="hasWeb(service)" class="flex flex-col gap-2" data-testid="attack-surface-service-web">
						<span :class="SECTION_LABEL">Web answer</span>
						<AttackSurfaceFacts :facts="web" />
					</section>

					<section v-if="service.ssh_hostkeys?.length" class="flex flex-col gap-2">
						<span :class="SECTION_LABEL">SSH host keys</span>
						<ul class="border-default divide-border m-0 flex list-none flex-col divide-y overflow-hidden rounded-lg border p-0">
							<li v-for="(key, index) of service.ssh_hostkeys" :key="index" class="flex flex-col gap-0.5 px-3 py-2">
								<span class="text-default text-sm"><AttackSurfaceSegments :segments="hostKeySegments(key)" /></span>
								<span class="text-secondary font-mono text-xs break-all"><AttackSurfaceText :text="key.sha256 ?? ''" /></span>
							</li>
						</ul>
					</section>

					<section v-if="service.scripts?.length" class="flex flex-col gap-2" data-testid="attack-surface-service-scripts">
						<span :class="SECTION_LABEL">Nmap scripts</span>
						<article
							v-for="script of service.scripts"
							:key="script.id"
							class="border-default flex flex-col gap-1.5 rounded-lg border px-3 py-2"
						>
							<div class="flex flex-wrap items-center gap-2">
								<span class="text-default font-mono text-xs">{{ script.id }}</span>
								<n-tag :type="scriptOutcome(script).type" size="tiny" round :bordered="false">
									{{ scriptOutcome(script).text }}
								</n-tag>
								<span v-if="script.reason" class="text-tertiary text-xs break-words"><AttackSurfaceText :text="script.reason" /></span>
							</div>
							<pre
								v-if="scriptText(script)"
								class="bg-secondary/40 text-default m-0 max-h-60 overflow-auto rounded-md p-2 font-mono text-xs break-all whitespace-pre-wrap"
							><AttackSurfaceText :text="scriptText(script)" /></pre>
						</article>
						<span class="text-tertiary text-xs">A script that failed or ran out of time tells nothing either way.</span>
					</section>
				</div>
			</n-spin>
		</n-drawer-content>
	</n-drawer>
</template>

<script setup lang="ts">
import type { AgentScope } from "./agents"
import type { Fact } from "./serviceFacts"
import type { AgentSaid, AttackSurfaceAssetDetail, AttackSurfaceServiceDetail } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NDrawer, NDrawerContent, NSpin, NTag, useMessage } from "naive-ui"
import { computed, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import { agentsUpdate } from "./agents"
import { isGuess, KIND_ICONS, portText, serviceText, SEVERITY_LABELS, SEVERITY_TAGS } from "./attackSurface"
import AttackSurfaceAgents from "./AttackSurfaceAgents.vue"
import AttackSurfaceFacts from "./AttackSurfaceFacts.vue"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceSoftware from "./AttackSurfaceSoftware.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText } from "./format"
import {
	certificateFacts,
	EXPIRY_TEXT,
	expiryOf,
	hasCertificate,
	hasWeb,
	hostKeySegments,
	identityFacts,
	scriptOutcome,
	scriptText,
	validFrom,
	webFacts
} from "./serviceFacts"
import { useLatest } from "./useLatest"

const { customerCode, serviceId } = defineProps<{ customerCode: string; serviceId: number | null }>()
const emit = defineEmits<{
	(e: "close"): void
	(e: "open-asset", assetId: number): void
	(e: "show-certificate", sha256: string): void
	(e: "changed"): void
}>()

const WIDTH = "min(720px, 100vw)"
const CertificateIcon = "carbon:certificate"

const message = useMessage()
const latest = useLatest()
const dFormats = useSettingsStore().dateFormat

const loading = ref(false)
const error = ref<string | null>(null)
const service = ref<AttackSurfaceServiceDetail | null>(null)
/** The service's asset: its open exposures, and what people said about its agents. */
const asset = ref<AttackSurfaceAssetDetail | null>(null)
const assetFailed = ref(false)
const saving = ref(false)

/** Only the open ports of what is the customer's have agents. */
const hasAgents = computed(() => service.value?.state === "open" && service.value.asset.scope === "in_scope")
const findings = computed(
	() => asset.value?.findings.filter(finding => finding.service_id === serviceId && finding.status === "open") ?? []
)
const identity = computed<Fact[]>(() => (service.value ? identityFacts(service.value) : []))
const certificate = computed<Fact[]>(() => (service.value ? certificateFacts(service.value) : []))
const web = computed<Fact[]>(() => (service.value ? webFacts(service.value) : []))
const expiry = computed(() => (service.value ? EXPIRY_TEXT[expiryOf(service.value)] : null))

function day(value: string): string {
	return dateText(value, dFormats.date)
}

const validity = computed(() => {
	const current = service.value
	if (!current) return ""
	const from = validFrom(current)
	const until = current.tls_not_after
	if (from && until) return `Valid from ${day(from)} until ${day(until)} (${dayjs(until).fromNow()})`
	if (until) return `Valid until ${day(until)} (${dayjs(until).fromNow()})`
	return ""
})

const seenText = computed(() => {
	const current = service.value
	if (!current) return ""
	const first = `First seen ${dayjs(current.first_seen_at).fromNow()}`
	return current.gone_at
		? `${first}, closed since ${dateText(current.gone_at, dFormats.datetime)}`
		: `${first}, last seen ${dayjs(current.last_seen_at).fromNow()}`
})

/** Read the port, and with it the software of its agents. */
async function load() {
	if (serviceId === null) return
	const wanted = serviceId
	loading.value = true
	try {
		const res = await latest.run(signal => Api.attackSurface.getService(customerCode, wanted, signal))
		if (!res || wanted !== serviceId) return
		service.value = res.data.service
		error.value = null
		if (!asset.value) void loadAsset(res.data.service.asset.id)
	} catch (err) {
		if (wanted === serviceId) error.value = getApiErrorMessage(err as ApiError) || "The port couldn't be read."
	} finally {
		if (!latest.busy()) loading.value = false
	}
}

async function loadAsset(assetId: number) {
	assetFailed.value = false
	try {
		const res = await Api.attackSurface.getAsset(customerCode, assetId)
		if (service.value?.asset.id === assetId) asset.value = res.data.asset
	} catch {
		if (service.value?.asset.id === assetId) assetFailed.value = true
	}
}

/** What the asset says of the port: its agents as they are now, and how much is listed in their software, not what. */
function takeAgents(from: AttackSurfaceAssetDetail) {
	const port = from.services.find(one => one.id === service.value?.id)
	if (service.value && port) service.value = { ...service.value, ...port }
}

/** Save what a person said about the agents, and read what is behind the port now. A stale version reads the asset again. */
async function say(scope: AgentScope, agents: AgentSaid[]): Promise<boolean> {
	const current = asset.value
	if (!current) return false
	saving.value = true
	try {
		const res = await Api.attackSurface.setAgents(customerCode, current.id, agentsUpdate(current, scope, agents))
		if (asset.value?.id === current.id) asset.value = res.data.asset
		takeAgents(res.data.asset)
		message.success(res.data.message)
		emit("changed")
		void load()
		return true
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The agent couldn't be saved.")
		if ((err as ApiError).response?.status === 409) {
			void loadAsset(current.id)
			void load()
		}
		return false
	} finally {
		saving.value = false
	}
}

watch(
	() => serviceId,
	id => {
		service.value = null
		asset.value = null
		error.value = null
		assetFailed.value = false
		if (id !== null) void load()
	},
	{ immediate: true }
)
</script>
