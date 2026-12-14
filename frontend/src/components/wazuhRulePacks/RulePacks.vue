<template>
	<div class="flex flex-col gap-4 p-4" data-testid="rule-packs">
		<n-card size="small">
			<div class="flex flex-wrap items-start justify-between gap-4">
				<div class="flex min-w-0 flex-col gap-1">
					<div class="text-lg font-semibold">
						<template v-if="release">SOCFortress release {{ release.sequence }}</template>
						<template v-else>No SOCFortress release stored yet</template>
					</div>
					<div v-if="release" class="text-secondary text-sm" data-testid="rule-packs-release">
						{{ releaseOrigin }} · commit
						<code>{{ release.commit.slice(0, 12) }}</code>
					</div>
					<div v-if="status?.last_check" class="flex flex-wrap items-center gap-2 text-sm">
						<span class="text-secondary">Last check</span>
						<n-tag size="small" :bordered="false" :type="OUTCOMES[status.last_check.outcome].tone">
							{{ OUTCOMES[status.last_check.outcome].label }}
						</n-tag>
						<span>{{ status.last_check.message }}</span>
					</div>
					<div v-if="status && !status.enabled" class="text-secondary text-sm">
						Checking is off on this CoPilot (WAZUH_RULE_PACKS_SYNC=off): upload the release's bundle.json
						instead.
					</div>
					<div v-if="status && !status.trusted_key_ids.length" class="text-warning text-sm">
						This CoPilot version trusts no SOCFortress release key yet, so no release can be verified.
					</div>
				</div>
				<div class="flex flex-wrap gap-2">
					<n-button
						size="small"
						type="primary"
						:disabled="!overview?.packs.length"
						data-testid="rule-packs-deploy"
						@click="openWizard()"
					>
						Deploy…
					</n-button>
					<n-button size="small" :loading="checking" :disabled="status?.running" @click="checkNow()">
						Check now
					</n-button>
					<n-button size="small" :loading="uploading" @click="fileInput?.click()">Upload release…</n-button>
					<n-button size="small" secondary :loading @click="load(true)">Read the manager again</n-button>
					<input
						ref="fileInput"
						type="file"
						accept=".json,application/json"
						class="hidden"
						@change="upload"
					/>
				</div>
			</div>
			<div class="text-secondary mt-3 text-xs" data-testid="rule-packs-note">{{ managerNote }}</div>
		</n-card>

		<n-alert v-if="overview?.manager.error && release" type="warning" :bordered="false">
			{{ overview.manager.error }}
		</n-alert>

		<n-spin :show="loading">
			<div v-if="overview?.packs.length" class="flex flex-col gap-3">
				<div class="flex flex-wrap items-center gap-3">
					<div class="flex flex-wrap gap-2" role="group" aria-label="Show packs">
						<n-button
							v-for="option of FILTERS"
							:key="option.value"
							size="small"
							round
							:secondary="filter !== option.value"
							:type="filter === option.value ? 'primary' : 'default'"
							:aria-pressed="filter === option.value"
							@click="filter = option.value"
						>
							{{ option.label }}
							<span class="ml-1.5 font-mono text-xs">{{ overview.counts[option.count] }}</span>
						</n-button>
					</div>
					<n-input
						v-model:value="search"
						size="small"
						clearable
						placeholder="Search packs"
						class="max-w-64!"
					/>
				</div>

				<div class="divide-border border-border flex flex-col divide-y rounded-lg border">
					<button
						v-for="pack of shown"
						:key="pack.id"
						type="button"
						class="hover:bg-primary/5 flex flex-col gap-2 px-4 py-3 text-left sm:flex-row sm:items-start sm:gap-3"
						:data-testid="`pack-${pack.id}`"
						@click="openPack(pack.id)"
					>
						<div class="shrink-0 sm:w-48">
							<n-tag size="small" :bordered="false" :type="PACK_STATES[pack.state].tone">
								<template #icon>
									<Icon :name="PACK_STATES[pack.state].icon" :size="14" />
								</template>
								{{ PACK_STATES[pack.state].label }}
							</n-tag>
						</div>
						<div class="min-w-0 grow">
							<div class="font-medium">
								{{ pack.title }}
								<span class="text-secondary font-mono text-xs">{{ pack.id }}</span>
							</div>
							<div class="text-secondary line-clamp-2 text-sm">{{ pack.summary }}</div>
						</div>
						<div class="flex shrink-0 flex-wrap items-center gap-1 text-xs sm:flex-col sm:items-end">
							<span class="text-secondary">{{ rulesText(pack.rule_count) }}</span>
							<n-tag v-if="pack.changed_since_previous" size="tiny" :bordered="false" type="info">
								New in this release
							</n-tag>
							<n-tag
								v-if="pack.ignored && pack.state === 'update_available'"
								size="tiny"
								:bordered="false"
							>
								Dismissed
							</n-tag>
							<n-tag v-if="pack.warnings.length" size="tiny" :bordered="false" type="warning">
								Duplicate copy
							</n-tag>
						</div>
					</button>
					<n-empty v-if="!shown.length" description="No pack matches" class="py-8" />
				</div>

				<n-alert
					v-if="overview.retired.length"
					type="warning"
					:bordered="false"
					title="Removed from the release, still loaded"
				>
					SOCFortress took these files out of its rules; the manager still loads them:
					<span class="font-mono">{{ retiredText }}</span>
				</n-alert>
				<div v-if="overview.local_files.length" class="text-secondary text-xs">
					The manager's own files, never compared: {{ overview.local_files.map(f => f.name).join(", ") }}
				</div>
			</div>
			<n-empty v-else-if="!loading" description="No release stored yet: check now, or upload one" class="py-12" />
		</n-spin>

		<DeploymentHistory ref="history" @changed="load(true)" />

		<n-drawer v-model:show="drawerOpen" width="min(720px, 100vw)" @after-leave="closePack()">
			<n-drawer-content v-if="openedPack" :title="openedPack.title" closable :native-scrollbar="false">
				<div class="flex flex-col gap-4">
					<div class="flex flex-wrap items-center gap-2">
						<n-tag size="small" :bordered="false" :type="PACK_STATES[openedPack.state].tone">
							{{ PACK_STATES[openedPack.state].label }}
						</n-tag>
						<span class="text-secondary font-mono text-xs">
							{{ openedPack.folder }} · rules {{ openedPack.ranges.join(", ") }}
						</span>
						<n-button
							v-if="openedPack.state !== 'up_to_date'"
							size="tiny"
							type="primary"
							secondary
							data-testid="pack-deploy"
							@click="openWizard([openedPack.id])"
						>
							Deploy this pack…
						</n-button>
						<n-button
							v-if="openedPack.state === 'update_available'"
							size="tiny"
							secondary
							@click="toggleIgnored(openedPack)"
						>
							{{ openedPack.ignored ? "Show the update again" : "Dismiss until it changes again" }}
						</n-button>
					</div>
					<p class="text-sm whitespace-pre-wrap">{{ openedPack.summary }}</p>
					<n-alert v-for="warning of openedPack.warnings" :key="warning" type="warning" :bordered="false">
						{{ warning }}
					</n-alert>

					<div>
						<div class="mb-2 font-semibold">Files</div>
						<div class="divide-border border-border flex flex-col divide-y rounded border">
							<div
								v-for="file of openedPack.files"
								:key="file.dir + file.name"
								class="flex flex-col gap-2 px-3 py-2 sm:flex-row sm:items-start sm:gap-3"
							>
								<div class="min-w-0 grow">
									<div class="font-mono text-sm break-all">{{ file.dir }}/{{ file.name }}</div>
									<div class="text-secondary text-xs">
										{{ fileContents(file) }}
										<template v-if="fileNote(file)">· {{ fileNote(file) }}</template>
									</div>
								</div>
								<div class="flex shrink-0 items-center gap-2">
									<n-tag size="small" :bordered="false" :type="FILE_STATES[file.state].tone">
										{{ FILE_STATES[file.state].label }}
									</n-tag>
									<n-button size="tiny" secondary @click="showDiff(openedPack.id, file.name)">
										{{ file.state === "new" ? "View" : "Diff" }}
									</n-button>
								</div>
							</div>
						</div>
					</div>

					<div v-if="openedPack.prerequisites.length">
						<div class="mb-2 font-semibold">Before it fires</div>
						<div class="flex flex-col gap-3">
							<div
								v-for="(item, i) of openedPack.prerequisites"
								:key="i"
								class="flex flex-col gap-2 text-sm"
							>
								<div>
									<n-tag size="tiny" :bordered="false">{{ item.kind.replaceAll("_", " ") }}</n-tag>
									<span class="ml-2 whitespace-pre-wrap">{{ item.text }}</span>
								</div>
								<pre v-if="item.snippet" :class="SNIPPET_CLASS">{{ item.snippet }}</pre>
							</div>
						</div>
					</div>
					<div v-if="openedPack.review_by.length" class="text-secondary text-xs">
						To review: {{ openedPack.review_by.map(r => `${r.group} by ${r.date}`).join("; ") }}
					</div>
				</div>
			</n-drawer-content>
		</n-drawer>

		<DeployWizard
			v-model:show="wizardOpen"
			:packs="overview?.packs ?? []"
			:initial-packs="wizardPacks"
			@started="history?.load()"
			@finished="deployFinished()"
		/>

		<n-modal v-model:show="diffOpen" preset="card" :title="diffTitle" class="max-w-[1100px]" segmented>
			<n-spin :show="diffLoading">
				<div v-if="diff?.truncated" class="text-warning mb-2 text-xs">The diff is cut at 4000 lines.</div>
				<div v-if="diff?.diff === ''" class="text-sm">The manager's copy and the release's are the same.</div>
				<div v-else-if="diff?.diff" class="text-secondary mb-2 text-xs">
					Lines marked − are the manager's copy, lines marked + the release's.
				</div>
				<div class="max-h-[70vh] overflow-auto font-mono text-xs whitespace-pre" data-testid="pack-file-diff">
					<div v-for="(line, i) of shownLines" :key="i" :class="DIFF_LINE_CLASS[line.kind]">
						{{ line.text || " " }}
					</div>
				</div>
			</n-spin>
		</n-modal>
	</div>
</template>

<script setup lang="ts">
import type { DiffLineKind, PackFilter } from "./packs"
import type { FileDiff, PacksOverview, PackStatus, SyncCheck, SyncStatus } from "@/types/wazuh-rule-packs"
import {
	NAlert,
	NButton,
	NCard,
	NDrawer,
	NDrawerContent,
	NEmpty,
	NInput,
	NModal,
	NSpin,
	NTag,
	useMessage
} from "naive-ui"
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import { formatDate } from "@/utils/format"
import DeploymentHistory from "./DeploymentHistory.vue"
import DeployWizard from "./DeployWizard.vue"
import {
	diffLines,
	FILE_STATES,
	fileContents,
	fileNote,
	FILTERS,
	OUTCOMES,
	PACK_STATES,
	plainLines,
	rulesText,
	visiblePacks
} from "./packs"

// A prerequisite's snippet (an ossec.conf block, a script's settings), kept as written.
const SNIPPET_CLASS = "bg-secondary max-h-60 overflow-auto rounded p-2 text-xs"
const DIFF_LINE_CLASS: Record<DiffLineKind, string> = {
	added: "bg-success/10 text-success",
	removed: "bg-error/10 text-error",
	hunk: "text-info",
	header: "text-secondary",
	same: ""
}

const message = useMessage()
const route = useRoute()
const router = useRouter()
const dFormats = useSettingsStore().dateFormat

const status = ref<SyncStatus | null>(null)
const overview = ref<PacksOverview | null>(null)
const loading = ref(false)
const checking = ref(false)
const uploading = ref(false)
const filter = ref<PackFilter>("all")
const search = ref("")
const fileInput = ref<HTMLInputElement | null>(null)
const diff = ref<FileDiff | null>(null)
const diffOpen = ref(false)
const diffLoading = ref(false)
const diffTitle = ref("")
const wizardOpen = ref(false)
const wizardPacks = ref<string[] | null>(null)
const history = ref<InstanceType<typeof DeploymentHistory> | null>(null)
let controller: AbortController | null = null

const release = computed(() => status.value?.release ?? overview.value?.release ?? null)
const shown = computed(() => visiblePacks(overview.value?.packs ?? [], filter.value, search.value))
const packQuery = computed(() => (typeof route.query.pack === "string" ? route.query.pack : null))
const openedPack = computed<PackStatus | null>(() => overview.value?.packs.find(p => p.id === packQuery.value) ?? null)
const drawerOpen = ref(false)
const shownLines = computed(() =>
	diff.value?.diff ? diffLines(diff.value.diff) : plainLines(diff.value?.release_content ?? "")
)

// Whole sentences built here, not in the template: Prettier puts text that follows an element on a line
// of its own, and the page would read "abc , from GitHub".
const releaseOrigin = computed(() => {
	const r = release.value
	if (!r) return ""
	const stored = formatDate(r.stored_at, dFormats.datetime)
	const how = r.source === "upload" ? `uploaded by ${r.uploaded_by ?? "an admin"}` : "fetched from GitHub"
	return `Published ${formatDate(r.created_at, dFormats.datetime)}, ${how} on ${stored}`
})
const managerNote = computed(() => {
	const parts = [
		"This compares each pack with the manager's own rule and decoder files. Only a deploy or a rollback, each reviewed first, changes them and restarts the manager."
	]
	const version = overview.value?.manager.version?.replace(/^v/, "")
	const tested = overview.value?.wazuh_tested ?? []
	if (version) parts.push(`The manager runs Wazuh ${version}.`)
	if (tested.length) parts.push(`This release was tested on Wazuh ${tested.join(", ")}.`)
	return parts.join(" ")
})
const retiredText = computed(() =>
	(overview.value?.retired ?? [])
		.map(f => `${f.dir}/${f.name}${f.released_content ? "" : " (changed here)"}`)
		.join(", ")
)

watch(openedPack, pack => (drawerOpen.value = !!pack), { immediate: true })

async function load(refresh = false) {
	controller?.abort()
	controller = new AbortController()
	const signal = controller.signal
	loading.value = true
	try {
		const [statusRes, packsRes] = await Promise.all([
			Api.wazuhRulePacks.status(signal),
			Api.wazuhRulePacks.packs(refresh, signal)
		])
		status.value = statusRes.data
		overview.value = packsRes.data
	} catch (err: any) {
		if (!signal.aborted) message.error(getApiErrorMessage(err) || "The SOCFortress packs couldn't be read.")
	} finally {
		if (!signal.aborted) loading.value = false
	}
}

function announce(check: SyncCheck) {
	const tone = OUTCOMES[check.outcome].tone
	const show = tone === "success" ? message.success : tone === "error" ? message.error : message.warning
	show(check.message, { duration: 8000 })
}

async function checkNow() {
	checking.value = true
	try {
		announce((await Api.wazuhRulePacks.checkNow()).data)
		await load()
	} catch (err: any) {
		message.error(getApiErrorMessage(err) || "The check couldn't run.")
	} finally {
		checking.value = false
	}
}

async function upload(event: Event) {
	const input = event.target as HTMLInputElement
	const file = input.files?.[0]
	input.value = ""
	if (!file) return
	uploading.value = true
	try {
		announce((await Api.wazuhRulePacks.upload(file)).data)
		await load()
	} catch (err: any) {
		message.error(getApiErrorMessage(err) || "The release couldn't be uploaded.")
	} finally {
		uploading.value = false
	}
}

function openWizard(packIds: string[] | null = null) {
	wizardPacks.value = packIds
	wizardOpen.value = true
}

function deployFinished() {
	history.value?.load()
	load(true)
}

function openPack(id: string) {
	router.push({ query: { ...route.query, tab: "packs", pack: id } })
}

function closePack() {
	if (!packQuery.value) return
	const { pack: _pack, ...query } = route.query
	router.replace({ query })
}

async function toggleIgnored(pack: PackStatus) {
	try {
		await Api.wazuhRulePacks.setIgnored(pack.id, !pack.ignored)
		await load()
	} catch (err: any) {
		message.error(getApiErrorMessage(err) || "The pack couldn't be changed.")
	}
}

async function showDiff(packId: string, fileName: string) {
	diff.value = null
	diffTitle.value = fileName
	diffOpen.value = true
	diffLoading.value = true
	try {
		diff.value = (await Api.wazuhRulePacks.fileDiff(packId, fileName)).data
	} catch (err: any) {
		diffOpen.value = false
		message.error(getApiErrorMessage(err) || "The file couldn't be compared.")
	} finally {
		diffLoading.value = false
	}
}

onMounted(() => load())
onBeforeUnmount(() => controller?.abort())
</script>
