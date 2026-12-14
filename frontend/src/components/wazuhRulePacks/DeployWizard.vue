<template>
	<n-modal
		:show
		preset="card"
		title="Deploy SOCFortress packs"
		class="max-w-[1000px]"
		segmented
		:mask-closable="false"
		data-testid="deploy-wizard"
		@update:show="close"
	>
		<div class="flex flex-col gap-4">
			<n-scrollbar x-scrollable trigger="none" class="hidden sm:block">
				<div class="pb-1">
					<n-steps :current size="small" :status="stepsStatus">
						<n-step v-for="title of STEPS" :key="title" :title />
					</n-steps>
				</div>
			</n-scrollbar>
			<div class="text-secondary text-sm sm:hidden" data-testid="deploy-step">{{ stepText }}</div>

			<!-- 1. The packs -->
			<div v-if="current === 1" class="flex flex-col gap-3" data-testid="deploy-choose">
				<div class="text-secondary text-sm">
					Every file of a chosen pack is compared with the manager in the next step; nothing is written until
					you confirm.
				</div>
				<n-input v-model:value="search" size="small" clearable placeholder="Search packs" class="max-w-64!" />
				<div
					class="divide-border border-border flex max-h-[50vh] flex-col divide-y overflow-auto rounded border"
				>
					<div
						v-for="(pack, index) of listed"
						:key="pack.id"
						class="hover:bg-primary/5 flex cursor-pointer items-start gap-3 px-3 py-2"
						:data-testid="`deploy-choose-${pack.id}`"
						@click="rowClick(pack.id, $event)"
					>
						<n-checkbox
							:checked="selected.includes(pack.id)"
							:aria-labelledby="`${uid}-pack-${index}`"
							class="mt-0.5"
							@update:checked="toggle(pack.id, $event)"
						/>
						<div class="min-w-0 grow">
							<div :id="`${uid}-pack-${index}`" class="font-medium">
								{{ pack.title }}
								<span class="text-secondary font-mono text-xs">{{ pack.id }}</span>
							</div>
							<div class="text-secondary line-clamp-1 text-xs">{{ pack.summary }}</div>
						</div>
						<n-tag size="small" :bordered="false" :type="PACK_STATES[pack.state].tone">
							{{ PACK_STATES[pack.state].label }}
						</n-tag>
					</div>
					<n-empty v-if="!listed.length" description="No pack matches" class="py-6" />
				</div>
				<div class="text-secondary text-xs">{{ selectedText }}</div>
			</div>

			<!-- 2. What it would do, read from the manager now -->
			<div v-else-if="current === 2" class="flex flex-col gap-3">
				<n-alert v-if="staleNotice" type="info" :bordered="false" data-testid="deploy-stale">
					{{ staleNotice }}
				</n-alert>
				<n-spin :show="previewing">
					<DeployReview v-if="preview" :preview @add-packs="addPacks" />
					<n-alert v-else-if="previewError" type="error" :bordered="false">{{ previewError }}</n-alert>
					<div v-else class="min-h-40" />
				</n-spin>
			</div>

			<!-- 3. The restart, named -->
			<div v-else-if="current === 3 && preview" class="flex flex-col gap-3" data-testid="deploy-confirm">
				<n-alert type="warning" :bordered="false" :title="confirmTitle">
					{{ restartText(preview) }}
				</n-alert>
				<div class="text-sm">{{ confirmDetail }}</div>
				<div class="text-secondary text-xs">
					If a check fails after the files are written, CoPilot puts every file back as it was. The deploy is
					recorded under Deployments, where it can be rolled back later.
				</div>
			</div>

			<!-- 4 and 5. The run, then its result -->
			<div v-else-if="current >= 4" class="flex flex-col gap-3">
				<DeploymentView v-if="deployment" :deployment />
				<n-spin v-else show><div class="min-h-40" /></n-spin>
				<div v-if="current === 4" class="text-secondary text-xs">
					Closing this doesn't stop the deploy: it goes on, and its progress stays under Deployments.
				</div>
			</div>
		</div>

		<template #footer>
			<div class="flex flex-wrap justify-end gap-2">
				<n-button v-if="current <= 3" @click="close(false)">Cancel</n-button>
				<n-button v-if="current === 2 || current === 3" secondary :disabled="previewing" @click="back()">
					Back
				</n-button>
				<n-button
					v-if="current === 1"
					type="primary"
					:disabled="!selected.length"
					data-testid="deploy-to-review"
					@click="review()"
				>
					Review
				</n-button>
				<template v-if="current === 2">
					<n-button secondary :loading="previewing" @click="review()">Read the manager again</n-button>
					<n-button
						type="primary"
						:disabled="previewing || !preview?.can_deploy"
						data-testid="deploy-continue"
						@click="current = 3"
					>
						Continue
					</n-button>
				</template>
				<n-button
					v-if="current === 3"
					type="warning"
					:loading="starting"
					data-testid="deploy-start"
					@click="start()"
				>
					Deploy and restart the manager
				</n-button>
				<n-button v-if="current >= 4" :type="current === 5 ? 'primary' : 'default'" @click="close(false)">
					Close
				</n-button>
			</div>
		</template>
	</n-modal>
</template>

<script setup lang="ts">
import type { Deployment, DeployPreview, PackStatus } from "@/types/wazuh-rule-packs"
import {
	NAlert,
	NButton,
	NCheckbox,
	NEmpty,
	NInput,
	NModal,
	NScrollbar,
	NSpin,
	NStep,
	NSteps,
	NTag,
	useMessage
} from "naive-ui"
import { computed, onBeforeUnmount, ref, useId, watch } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"
import {
	changesText,
	defaultSelection,
	isFinished,
	plural,
	previewFromConflict,
	restartText,
	selectablePacks
} from "./deploy"
import DeploymentView from "./DeploymentView.vue"
import DeployReview from "./DeployReview.vue"
import { PACK_STATES } from "./packs"

const props = defineProps<{ show: boolean; packs: PackStatus[]; initialPacks?: string[] | null }>()
const emit = defineEmits<{ (e: "update:show", value: boolean): void; (e: "started"): void; (e: "finished"): void }>()

const POLL_MS = 2000
const STEPS = ["Choose", "Review", "Confirm", "Deploy", "Result"]

const message = useMessage()
const uid = useId()
const current = ref(1)
const selected = ref<string[]>([])
const search = ref("")
const preview = ref<DeployPreview | null>(null)
const previewing = ref(false)
const previewError = ref("")
const staleNotice = ref("")
const starting = ref(false)
const deployment = ref<Deployment | null>(null)
let controller: AbortController | null = null
let timer: ReturnType<typeof setTimeout> | null = null

const listed = computed(() => selectablePacks(props.packs, search.value))
const stepText = computed(() => `Step ${current.value} of ${STEPS.length}: ${STEPS[current.value - 1]}`)
const selectedText = computed(() =>
	selected.value.length ? `${plural(selected.value.length, "pack", "packs")} chosen.` : "Choose at least one pack."
)
const stepsStatus = computed(() => {
	if (current.value === 2 && preview.value && !preview.value.can_deploy) return "error"
	if (current.value === 5 && deployment.value?.state !== "succeeded") return "error"
	return current.value === 5 ? "finish" : "process"
})
const confirmTitle = computed(() => {
	const nodes = preview.value?.nodes.length ?? 1
	return `The manager restarts on ${plural(nodes, "node", "nodes")}`
})
const confirmDetail = computed(() => {
	const p = preview.value
	if (!p) return ""
	return `${changesText(p.writes, p.deletes)} for ${p.selection.packs.join(", ")}, from release ${p.release_sequence}.`
})

watch(
	() => props.show,
	open => {
		if (open) reset()
		else stop()
	},
	{ immediate: true }
)

function reset() {
	stop()
	current.value = 1
	search.value = ""
	preview.value = null
	previewError.value = ""
	staleNotice.value = ""
	deployment.value = null
	starting.value = false
	const known = new Set(props.packs.map(p => p.id))
	const initial = (props.initialPacks ?? []).filter(id => known.has(id))
	selected.value = initial.length ? initial : defaultSelection(props.packs)
}

function stop() {
	controller?.abort()
	controller = null
	if (timer) clearTimeout(timer)
	timer = null
}

function close(value: boolean) {
	if (value) return
	stop()
	emit("update:show", false)
}

function toggle(id: string, checked: boolean) {
	selected.value = checked ? [...new Set([...selected.value, id])] : selected.value.filter(x => x !== id)
}

/** A click anywhere on a pack's row ticks it; a click on the checkbox is the checkbox's own. */
function rowClick(id: string, event: MouseEvent) {
	if ((event.target as Element | null)?.closest(".n-checkbox")) return
	toggle(id, !selected.value.includes(id))
}

function addPacks(ids: string[]) {
	selected.value = [...new Set([...selected.value, ...ids])]
	staleNotice.value = ""
	review()
}

function back() {
	if (current.value === 3) {
		current.value = 2
		return
	}
	stop()
	previewing.value = false
	current.value = 1
}

async function review() {
	stop()
	controller = new AbortController()
	const signal = controller.signal
	current.value = 2
	previewing.value = true
	previewError.value = ""
	try {
		preview.value = (await Api.wazuhRulePacks.preview({ packs: selected.value, files: [] }, signal)).data
	} catch (err: any) {
		if (signal.aborted) return
		preview.value = null
		previewError.value = getApiErrorMessage(err) || "The manager couldn't be read for a preview."
	} finally {
		if (!signal.aborted) previewing.value = false
	}
}

async function start() {
	const p = preview.value
	if (!p) return
	starting.value = true
	try {
		const started = (await Api.wazuhRulePacks.deploy({ ...p.selection, review_token: p.review_token })).data
		current.value = 4
		emit("started")
		follow(started.deployment_id)
	} catch (err: any) {
		const fresh = previewFromConflict(err)
		if (fresh) {
			preview.value = fresh
			staleNotice.value = getApiErrorMessage(err) || "The manager changed since this review: review it again."
			current.value = 2
		} else {
			message.error(getApiErrorMessage(err) || "The deploy couldn't start.")
		}
	} finally {
		starting.value = false
	}
}

/** Read the deployment every POLL_MS until it ends. */
function follow(id: string) {
	stop()
	controller = new AbortController()
	const signal = controller.signal
	const tick = async () => {
		try {
			deployment.value = (await Api.wazuhRulePacks.deployment(id, signal)).data
		} catch (err: any) {
			if (signal.aborted) return
			if (err?.response?.status === 404) {
				message.error("The deployment's record couldn't be found.")
				return
			}
		}
		if (signal.aborted) return
		if (deployment.value && isFinished(deployment.value.state)) {
			current.value = 5
			emit("finished")
			return
		}
		timer = setTimeout(tick, POLL_MS)
	}
	tick()
}

onBeforeUnmount(stop)
</script>
