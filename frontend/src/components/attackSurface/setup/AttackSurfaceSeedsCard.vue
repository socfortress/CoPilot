<template>
	<section class="border-default bg-default flex flex-col overflow-hidden rounded-lg border" data-testid="attack-surface-seeds">
		<header class="bg-secondary border-default flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-3">
			<div class="flex min-w-0 flex-col gap-0.5">
				<span class="text-default font-semibold">Seeds</span>
				<span class="text-secondary text-xs">
					What the customer declares as its own: the scans start from these, and only what they lead to is scanned.
				</span>
			</div>
			<span v-if="limit" class="text-tertiary ml-auto text-xs">{{ seeds.length }} of {{ limit }}</span>
			<n-button v-if="canEdit" size="small" secondary data-testid="attack-surface-seeds-import" @click="openImport()">
				<template #icon><Icon :name="ImportIcon" /></template>
				Import…
			</n-button>
		</header>

		<div class="flex flex-col gap-4 px-4 py-4">
			<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>
			<span v-if="!lookupsEnabled && seeds.length" class="text-tertiary text-xs">
				This CoPilot asks no outside service about seeds, so who a range is registered to isn't checked.
			</span>

			<!-- Adding one. -->
			<form v-if="canEdit" class="grid gap-2 sm:grid-cols-[11rem_minmax(0,1fr)]" @submit.prevent="add()">
				<n-select v-model:value="form.kind" :options="KIND_OPTIONS" size="small" aria-label="Kind of seed" data-testid="attack-surface-seed-kind" />
				<n-input
					v-model:value="form.value"
					size="small"
					:maxlength="300"
					:placeholder="PLACEHOLDERS[form.kind]"
					aria-label="Seed"
					data-testid="attack-surface-seed-value"
				/>
				<span class="text-tertiary text-xs sm:col-span-2">{{ SEED_KIND_HINTS[form.kind] }}</span>
				<n-input
					v-model:value="form.note"
					size="small"
					:maxlength="500"
					placeholder="A note, such as where the customer said so"
					aria-label="Note"
					class="sm:col-span-2"
				/>
				<div class="flex items-center gap-2 sm:col-span-2">
					<n-button
						attr-type="submit"
						type="primary"
						size="small"
						:disabled="!form.value.trim() || full"
						:loading="adding"
						data-testid="attack-surface-seed-add"
					>
						<template #icon><Icon :name="AddIcon" /></template>
						Add seed
					</n-button>
					<span v-if="full" class="text-warning text-xs">This customer has as many seeds as it may.</span>
				</div>
			</form>

			<div v-if="loading && !seeds.length" class="flex flex-col gap-2">
				<n-skeleton v-for="n of 2" :key="n" :height="56" :sharp="false" class="rounded-md" />
			</div>
			<n-empty
				v-else-if="!seeds.length && !error"
				description="No seed yet: nothing can be scanned until the customer's domains, names or ranges are declared."
				class="py-6"
			/>
			<ul v-else class="border-default divide-border m-0 flex list-none flex-col divide-y overflow-hidden rounded-lg border p-0">
				<li v-for="seed of seeds" :key="seed.id" class="flex flex-col gap-1.5 px-3 py-2.5" :data-testid="`attack-surface-seed-${seed.id}`">
					<div class="flex flex-wrap items-center gap-2">
						<n-tag size="tiny" round :bordered="false">{{ SEED_KIND_LABELS[seed.kind] }}</n-tag>
						<span class="text-default min-w-0 font-mono text-sm break-all"><AttackSurfaceText :text="seed.value" /></span>
						<n-tag size="tiny" round :bordered="false" :type="seed.source === 'manual' ? 'default' : 'info'">
							{{ SEED_SOURCE_LABELS[seed.source] ?? seed.source }}
						</n-tag>
						<n-tag v-if="seed.source_gone" type="warning" size="tiny" round :bordered="false">
							<template #icon><Icon :name="WarningIcon" :size="12" /></template>
							Its source no longer says so
						</n-tag>
						<span v-if="canEdit" class="ml-auto flex items-center gap-1">
							<n-button
								v-if="lookupsEnabled && seed.kind !== 'host'"
								size="tiny"
								quaternary
								:loading="checking === seed.id"
								:data-testid="`attack-surface-seed-check-${seed.id}`"
								@click="check(seed)"
							>
								Check again
							</n-button>
							<n-popconfirm positive-text="Remove" negative-text="Keep it" @positive-click="remove(seed)">
								<template #trigger>
									<n-button size="tiny" quaternary type="error" :loading="removing === seed.id" :data-testid="`attack-surface-seed-remove-${seed.id}`">
										Remove
									</n-button>
								</template>
								<div class="max-w-72">
									What only this seed led to stops being scanned, and becomes a candidate.
								</div>
							</n-popconfirm>
						</span>
					</div>
					<span v-if="seed.note" class="text-secondary text-xs break-words"><AttackSurfaceText :text="seed.note" /></span>
					<div v-if="hasHints(seed)" class="flex flex-wrap items-center gap-1.5 text-xs">
						<span v-if="registrationSegments(seed.hints.registration).length" class="text-secondary">
							<AttackSurfaceSegments :segments="registrationSegments(seed.hints.registration)" />
						</span>
						<n-tag v-if="seed.hints.entra" :type="ENTRA_TEXT[seed.hints.entra]?.type ?? 'default'" size="tiny" round :bordered="false">
							{{ ENTRA_TEXT[seed.hints.entra]?.text ?? seed.hints.entra }}
						</n-tag>
						<n-tag v-if="seed.hints.claimed_elsewhere" type="warning" size="tiny" round :bordered="false">
							<template #icon><Icon :name="WarningIcon" :size="12" /></template>
							Another customer declares some of it too
						</n-tag>
						<span v-if="seed.hints.checked_at" class="text-tertiary">checked {{ dayjs(seed.hints.checked_at).fromNow() }}</span>
					</div>
					<span class="text-tertiary text-2xs"><AttackSurfaceSegments :segments="addedText(seed)" /></span>
				</li>
			</ul>
		</div>

		<!-- What Customer Knowledge and the customer's WAFs know of. -->
		<n-modal
			v-model:show="importOpen"
			preset="card"
			title="Import seeds"
			:style="{ width: 'min(680px, 96vw)' }"
			data-testid="attack-surface-import"
		>
			<div class="flex flex-col gap-3">
				<p class="text-secondary m-0 text-sm">
					Ranges recorded in the customer's Knowledge, and the sites its WAFs protect. Pick the ones that are the
					customer's own.
				</p>
				<n-alert v-for="waf of unreadWafs" :key="waf.waf_id" type="warning" :bordered="false" class="text-xs">
					<AttackSurfaceSegments :segments="[{ text: 'The WAF ' }, { text: waf.name, untrusted: true }, { text: ` couldn't be read: ${waf.reason}` }]" />
				</n-alert>
				<n-alert v-if="importError" type="error" :bordered="false">{{ importError }}</n-alert>
				<n-spin :show="loadingSuggestions">
					<n-empty v-if="!suggestions.length && !loadingSuggestions && !importError" description="Nothing to import" class="py-6" />
					<ul v-else class="border-default divide-border m-0 flex max-h-96 list-none flex-col divide-y overflow-auto rounded-lg border p-0">
						<li v-for="suggestion of suggestions" :key="suggestionKey(suggestion)" class="flex items-start gap-3 px-3 py-2">
							<n-checkbox
								:checked="suggestion.added || picked.has(suggestionKey(suggestion))"
								:disabled="!importable(suggestion)"
								:aria-label="`Import ${suggestion.value}`"
								@update:checked="toggle(suggestion, $event)"
							/>
							<div class="flex min-w-0 flex-col gap-0.5">
								<span class="flex flex-wrap items-center gap-2">
									<span class="text-default font-mono text-sm break-all"><AttackSurfaceText :text="suggestion.value" /></span>
									<n-tag size="tiny" round :bordered="false">{{ SEED_KIND_LABELS[suggestion.kind] }}</n-tag>
									<n-tag v-if="suggestion.added" type="success" size="tiny" round :bordered="false">already a seed</n-tag>
								</span>
								<span class="text-tertiary text-xs">
									<AttackSurfaceSegments :segments="suggestionSource(suggestion)" />
								</span>
								<span v-if="suggestion.problem" class="text-warning text-xs">{{ suggestion.problem }}</span>
							</div>
						</li>
					</ul>
				</n-spin>
				<n-alert v-if="importResult" type="info" :bordered="false" class="text-xs" data-testid="attack-surface-import-result">
					{{ importResult }}
				</n-alert>
			</div>
			<template #footer>
				<div class="flex justify-end gap-2">
					<n-button @click="importOpen = false">Close</n-button>
					<n-button
						type="primary"
						:disabled="!picked.size"
						:loading="importing"
						data-testid="attack-surface-import-submit"
						@click="runImport()"
					>
						Import {{ picked.size || "" }}
					</n-button>
				</div>
			</template>
		</n-modal>
	</section>
</template>

<script setup lang="ts">
import type { Segment } from "../attackSurface"
import type { AttackSurfaceSeed, SeedKind, SeedSuggestion } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NCheckbox, NEmpty, NInput, NModal, NPopconfirm, NSelect, NSkeleton, NSpin, NTag, useMessage } from "naive-ui"
import { computed, reactive, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import { ENTRA_TEXT, SEED_KIND_HINTS, SEED_KIND_LABELS, SEED_SOURCE_LABELS } from "../attackSurface"
import AttackSurfaceSegments from "../AttackSurfaceSegments.vue"
import AttackSurfaceText from "../AttackSurfaceText.vue"
import { dateText } from "../format"
import { importable, importSummary, registrationSegments, suggestionKey } from "./seeds"

const { customerCode, canEdit } = defineProps<{ customerCode: string; canEdit: boolean }>()
const emit = defineEmits<{ (e: "changed"): void }>()

const AddIcon = "carbon:add"
const ImportIcon = "carbon:document-import"
const WarningIcon = "carbon:warning-alt"
const KIND_OPTIONS = (Object.keys(SEED_KIND_LABELS) as SeedKind[]).map(kind => ({ label: SEED_KIND_LABELS[kind], value: kind }))
const PLACEHOLDERS: Record<SeedKind, string> = {
	domain: "example.com",
	host: "vpn.example.com",
	range: "203.0.113.0/24"
}

const message = useMessage()
const dFormats = useSettingsStore().dateFormat

const loading = ref(false)
const error = ref<string | null>(null)
const seeds = ref<AttackSurfaceSeed[]>([])
const limit = ref(0)
const lookupsEnabled = ref(true)
const adding = ref(false)
const checking = ref<number | null>(null)
const removing = ref<number | null>(null)
const form = reactive<{ kind: SeedKind; value: string; note: string }>({ kind: "domain", value: "", note: "" })

const importOpen = ref(false)
const loadingSuggestions = ref(false)
const importing = ref(false)
const importError = ref<string | null>(null)
const importResult = ref<string | null>(null)
const suggestions = ref<SeedSuggestion[]>([])
const unreadWafs = ref<{ waf_id: number; name: string; reason: string }[]>([])
const picked = ref(new Set<string>())

const full = computed(() => limit.value > 0 && seeds.value.length >= limit.value)

function hasHints(seed: AttackSurfaceSeed): boolean {
	const hints = seed.hints
	return Boolean(hints.registration || hints.entra || hints.claimed_elsewhere || hints.checked_at)
}

/** Who added it, and when. A username is a person's text, kept apart. */
function addedText(seed: AttackSurfaceSeed): Segment[] {
	const parts: Segment[] = [{ text: "Added" }]
	if (seed.created_by_username) parts.push({ text: " by " }, { text: seed.created_by_username, untrusted: true })
	parts.push({ text: ` on ${dateText(seed.created_at, dFormats.date)}` })
	return parts
}

function suggestionSource(suggestion: SeedSuggestion): Segment[] {
	const segments: Segment[] = [{ text: suggestion.source === "waf" ? "WAF " : "Customer Knowledge" }]
	if (suggestion.source === "waf" && suggestion.source_name) segments.push({ text: suggestion.source_name, untrusted: true })
	if (suggestion.label) segments.push({ text: ": " }, { text: suggestion.label, untrusted: true })
	return segments
}

async function load() {
	loading.value = true
	try {
		const res = await Api.attackSurface.getSeeds(customerCode)
		seeds.value = res.data.seeds
		limit.value = res.data.limit
		lookupsEnabled.value = res.data.lookups_enabled
		error.value = null
	} catch (err) {
		error.value = getApiErrorMessage(err as ApiError) || "The seeds couldn't be read."
	} finally {
		loading.value = false
	}
}

async function add() {
	if (!form.value.trim() || adding.value) return
	adding.value = true
	try {
		const res = await Api.attackSurface.addSeed(customerCode, {
			kind: form.kind,
			value: form.value.trim(),
			note: form.note.trim() || null
		})
		message.success(res.data.message)
		form.value = ""
		form.note = ""
		await load()
		emit("changed")
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The seed couldn't be added.")
	} finally {
		adding.value = false
	}
}

async function check(seed: AttackSurfaceSeed) {
	checking.value = seed.id
	try {
		const res = await Api.attackSurface.checkSeed(customerCode, seed.id)
		seeds.value = seeds.value.map(item => (item.id === seed.id ? res.data.seed : item))
		message.success(res.data.message)
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The seed couldn't be checked.")
	} finally {
		checking.value = null
	}
}

async function remove(seed: AttackSurfaceSeed) {
	removing.value = seed.id
	try {
		const res = await Api.attackSurface.deleteSeed(customerCode, seed.id)
		message.success(res.data.message)
		await load()
		emit("changed")
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "The seed couldn't be removed.")
	} finally {
		removing.value = null
	}
}

function toggle(suggestion: SeedSuggestion, checked: boolean) {
	const next = new Set(picked.value)
	if (checked) next.add(suggestionKey(suggestion))
	else next.delete(suggestionKey(suggestion))
	picked.value = next
}

async function openImport() {
	importOpen.value = true
	importError.value = null
	importResult.value = null
	picked.value = new Set()
	loadingSuggestions.value = true
	try {
		const res = await Api.attackSurface.getSuggestions(customerCode)
		suggestions.value = res.data.suggestions
		unreadWafs.value = res.data.unread_wafs
	} catch (err) {
		suggestions.value = []
		unreadWafs.value = []
		importError.value = getApiErrorMessage(err as ApiError) || "What could be imported couldn't be read."
	} finally {
		loadingSuggestions.value = false
	}
}

async function runImport() {
	const items = suggestions.value
		.filter(suggestion => importable(suggestion) && picked.value.has(suggestionKey(suggestion)))
		.map(suggestion => ({ source: suggestion.source, source_ref: suggestion.source_ref, value: suggestion.value }))
	if (!items.length) return
	importing.value = true
	try {
		const res = await Api.attackSurface.importSeeds(customerCode, items)
		importResult.value = importSummary(res.data.results)
		const added = new Set(
			res.data.results.filter(result => result.outcome !== "refused").map(result => suggestionKey(result))
		)
		suggestions.value = suggestions.value.map(suggestion =>
			added.has(suggestionKey(suggestion)) ? { ...suggestion, added: true } : suggestion
		)
		const refused = new Map(
			res.data.results.filter(result => result.outcome === "refused").map(result => [suggestionKey(result), result.problem ?? "Refused"])
		)
		suggestions.value = suggestions.value.map(suggestion =>
			refused.has(suggestionKey(suggestion)) ? { ...suggestion, problem: refused.get(suggestionKey(suggestion)) ?? null } : suggestion
		)
		picked.value = new Set()
		await load()
		emit("changed")
	} catch (err) {
		importError.value = getApiErrorMessage(err as ApiError) || "The seeds couldn't be imported."
	} finally {
		importing.value = false
	}
}

watch(
	() => customerCode,
	() => {
		seeds.value = []
		void load()
	},
	{ immediate: true }
)
</script>
