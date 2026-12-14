<template>
	<n-card size="small" data-testid="deployment-history">
		<div class="mb-2 flex flex-wrap items-center justify-between gap-2">
			<div class="font-semibold">Deployments</div>
			<n-button size="tiny" secondary :loading @click="load()">Refresh</n-button>
		</div>
		<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>
		<div v-else-if="!items.length && !loading" class="text-secondary text-sm">
			No deploy yet. Each deploy and rollback is listed here, newest first.
		</div>
		<div v-if="items.length" class="divide-border border-border flex flex-col divide-y rounded border">
			<button
				v-for="item of items"
				:key="item.id"
				type="button"
				class="hover:bg-primary/5 flex flex-col gap-1 px-3 py-2 text-left sm:flex-row sm:items-center sm:gap-3"
				:data-testid="`deployment-${item.id}`"
				@click="open(item.id)"
			>
				<div class="shrink-0 sm:w-52">
					<n-tag size="small" :bordered="false" :type="DEPLOYMENT_STATES[item.state].tone">
						<template #icon>
							<Icon :name="DEPLOYMENT_STATES[item.state].icon" :size="14" />
						</template>
						{{ DEPLOYMENT_STATES[item.state].label }}
					</n-tag>
				</div>
				<div class="min-w-0 grow text-sm">{{ itemText(item) }}</div>
				<div class="text-secondary shrink-0 text-xs">{{ formatDate(item.started_at, dFormats.datetime) }}</div>
			</button>
		</div>

		<n-modal
			:show="!!openedId"
			preset="card"
			:title="openedTitle"
			class="max-w-[900px]"
			segmented
			data-testid="deployment-modal"
			@update:show="value => !value && close()"
		>
			<n-spin :show="!opened && !openError">
				<n-alert v-if="openError" type="error" :bordered="false">{{ openError }}</n-alert>
				<DeploymentView v-else-if="opened" :deployment="opened" />
				<div v-else class="min-h-40" />
			</n-spin>
			<template #footer>
				<div class="flex flex-wrap justify-end gap-2">
					<n-button
						v-if="opened?.can_roll_back"
						type="warning"
						secondary
						data-testid="deployment-rollback-open"
						@click="confirming = true"
					>
						Roll back this deployment…
					</n-button>
					<n-button @click="close()">Close</n-button>
				</div>
			</template>
		</n-modal>

		<n-modal
			v-model:show="confirming"
			preset="card"
			title="Roll back this deployment?"
			class="max-w-[560px]"
			data-testid="deployment-rollback-confirm"
		>
			<div class="flex flex-col gap-2 text-sm">
				<div>{{ rollbackText }}</div>
				<div class="text-secondary text-xs">
					A file changed on the manager since the deployment isn't rolled back over: the rollback is then
					refused, and nothing changes.
				</div>
			</div>
			<template #footer>
				<div class="flex justify-end gap-2">
					<n-button @click="confirming = false">Cancel</n-button>
					<n-button
						type="warning"
						:loading="rollingBack"
						data-testid="deployment-rollback"
						@click="rollBack()"
					>
						Roll back and restart the manager
					</n-button>
				</div>
			</template>
		</n-modal>
	</n-card>
</template>

<script setup lang="ts">
import type { Deployment, DeploymentSummary } from "@/types/wazuh-rule-packs"
import { NAlert, NButton, NCard, NModal, NSpin, NTag, useMessage } from "naive-ui"
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import { formatDate } from "@/utils/format"
import { changesText, DEPLOYMENT_STATES, isFinished } from "./deploy"
import DeploymentView from "./DeploymentView.vue"

const emit = defineEmits<{ (e: "changed"): void }>()

const POLL_MS = 2000
const LIST_POLL_MS = 10000

const message = useMessage()
const route = useRoute()
const router = useRouter()
const dFormats = useSettingsStore().dateFormat

const items = ref<DeploymentSummary[]>([])
const loading = ref(false)
const error = ref("")
const opened = ref<Deployment | null>(null)
const openError = ref("")
const confirming = ref(false)
const rollingBack = ref(false)
let listController: AbortController | null = null
let listTimer: ReturnType<typeof setTimeout> | null = null
let openController: AbortController | null = null
let openTimer: ReturnType<typeof setTimeout> | null = null

const openedId = computed(() => (typeof route.query.deployment === "string" ? route.query.deployment : null))
const openedTitle = computed(() => {
	if (!opened.value) return "Deployment"
	return opened.value.kind === "rollback" ? "Rollback" : "Deploy"
})
// Whole sentences built here: Prettier puts text that follows an element on a line of its own.
const rollbackText = computed(() => {
	const d = opened.value
	if (!d) return ""
	const files = d.files.length === 1 ? "its file" : `its ${d.files.length} files`
	return `This puts ${files} back as they were before ${d.id} and restarts the manager.`
})

function itemText(item: DeploymentSummary): string {
	const what =
		item.kind === "rollback"
			? `Rollback of ${item.rollback_of}`
			: `Deploy of ${item.packs.join(", ") || "single files"}`
	const parts = [what]
	if (item.release_sequence !== null && item.kind === "deploy") parts.push(`release ${item.release_sequence}`)
	parts.push(changesText(item.writes, item.deletes))
	if (item.requested_by) parts.push(`by ${item.requested_by}`)
	if (item.rolled_back_by) parts.push("rolled back since")
	return parts.join(" · ")
}

async function load() {
	listController?.abort()
	if (listTimer) clearTimeout(listTimer)
	listController = new AbortController()
	const signal = listController.signal
	loading.value = true
	try {
		items.value = (await Api.wazuhRulePacks.deployments(signal)).data
		error.value = ""
	} catch (err: any) {
		if (!signal.aborted) error.value = getApiErrorMessage(err) || "The deployments couldn't be read."
	} finally {
		if (!signal.aborted) {
			loading.value = false
			if (items.value.some(item => !isFinished(item.state))) listTimer = setTimeout(load, LIST_POLL_MS)
		}
	}
}

function stopOpened() {
	openController?.abort()
	openController = null
	if (openTimer) clearTimeout(openTimer)
	openTimer = null
}

/** Read the opened deployment, and again every POLL_MS while it runs. */
function follow(id: string) {
	stopOpened()
	opened.value = null
	openError.value = ""
	openController = new AbortController()
	const signal = openController.signal
	let wasRunning = false
	const tick = async () => {
		try {
			opened.value = (await Api.wazuhRulePacks.deployment(id, signal)).data
		} catch (err: any) {
			if (signal.aborted) return
			openError.value = getApiErrorMessage(err) || "The deployment couldn't be read."
			return
		}
		if (signal.aborted) return
		if (!isFinished(opened.value.state)) {
			wasRunning = true
			openTimer = setTimeout(tick, POLL_MS)
		} else if (wasRunning) {
			load()
			emit("changed")
		}
	}
	tick()
}

watch(
	openedId,
	id => {
		if (id) {
			follow(id)
			return
		}
		stopOpened()
		opened.value = null
	},
	{ immediate: true }
)

function open(id: string) {
	router.push({ query: { ...route.query, deployment: id } })
}

function close() {
	if (!openedId.value) return
	const { deployment: _deployment, ...query } = route.query
	router.replace({ query })
}

async function rollBack() {
	const d = opened.value
	if (!d) return
	rollingBack.value = true
	try {
		const started = (await Api.wazuhRulePacks.rollback(d.id)).data
		confirming.value = false
		message.info(started.message, { duration: 8000 })
		router.replace({ query: { ...route.query, deployment: started.deployment_id } })
		load()
	} catch (err: any) {
		message.error(getApiErrorMessage(err) || "The rollback couldn't start.", { duration: 10000 })
	} finally {
		rollingBack.value = false
	}
}

defineExpose({ load })

onMounted(load)
onBeforeUnmount(() => {
	listController?.abort()
	if (listTimer) clearTimeout(listTimer)
	stopOpened()
})
</script>
