<template>
	<UbaSection title="Identity review">
		<template #description>
			Accounts UBA learned from events and the customer's directory users may be the same person. Merging moves
			the account's findings, alerts, history and risk to the selected identity. UBA runs a merge within a minute.
			<template v-if="!isAdmin">Only admins can merge or correct account links.</template>
		</template>

		<UbaError v-if="error" :error />
		<n-spin v-else :show="loading" class="min-h-16">
			<div v-if="review" class="flex flex-col gap-7">
				<!-- Pairs to merge: what links them, the two identities, the decision. -->
				<div class="flex flex-col gap-2.5" data-testid="uba-review-candidates">
					<header class="flex items-baseline gap-2">
						<span class="text-sm font-semibold">Probably the same person</span>
						<span class="count font-mono text-[11px] tabular-nums">{{ review.candidates.length }}</span>
					</header>
					<p v-if="!review.candidates.length" class="text-secondary m-0 text-xs">
						{{
							review.has_directory
								? "Nothing to review: the directory sync found no account that another identity already owns."
								: "Merge suggestions come from a directory sync, and none is connected for this customer."
						}}
					</p>
					<article
						v-for="c of review.candidates"
						:key="c.id"
						class="panel border-default @container overflow-hidden rounded-lg border"
						data-testid="uba-review-candidate"
					>
						<header
							class="pair-head border-default flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-3 py-2"
						>
							<div class="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1">
								<Icon name="carbon:link" :size="14" class="text-primary shrink-0" />
								<span class="text-secondary text-xs">Both claim</span>
								<span class="shared-alias flex min-w-0 items-center gap-1.5 font-mono text-xs">
									<span v-if="splitAlias(c.alias).type" class="shared-type text-[10px]">
										{{ splitAlias(c.alias).type }}
									</span>
									<span class="truncate" :title="splitAlias(c.alias).value">
										{{ splitAlias(c.alias).value }}
									</span>
								</span>
								<span class="text-tertiary font-mono text-[11px]">{{ linkOrigin(c) }}</span>
							</div>
							<div v-if="isAdmin" class="flex shrink-0 gap-2">
								<n-button
									size="small"
									quaternary
									:disabled="busy === c.identity.id"
									@click="dismiss(c)"
								>
									Not the same
								</n-button>
								<n-popconfirm @positive-click="merge(c.identity.id, c.candidate.id)">
									<template #trigger>
										<n-button
											size="small"
											type="primary"
											secondary
											:loading="busy === c.identity.id"
										>
											Merge
										</n-button>
									</template>
									Merge {{ label(c.identity) }} into {{ label(c.candidate) }}? This moves its findings
									and risk.
								</n-popconfirm>
							</div>
						</header>
						<div class="grid items-start gap-3 px-3 py-3 @2xl:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
							<IdentityCard
								caption="Learned from events"
								:identity="c.identity"
								:shared-alias="c.alias"
							/>
							<span
								class="merge-arrow grid size-7 place-items-center self-center rounded-full"
								title="merges into"
							>
								<!-- The icon's own display beats a utility class: hide its wrapper instead. -->
								<span class="flex @2xl:hidden"><Icon name="carbon:arrow-down" :size="14" /></span>
								<span class="hidden @2xl:flex"><Icon name="carbon:arrow-right" :size="14" /></span>
							</span>
							<IdentityCard caption="Directory user" :identity="c.candidate" :shared-alias="c.alias" />
						</div>
					</article>
				</div>

				<!-- Accounts no directory user matched: the account, then merge-into or keep. -->
				<div v-if="review.has_directory" class="flex flex-col gap-2.5" data-testid="uba-review-unmatched">
					<header class="flex flex-col gap-1">
						<div class="flex items-baseline gap-2">
							<span class="text-sm font-semibold">Accounts not matched to the directory</span>
							<span class="count font-mono text-[11px] tabular-nums">{{ review.unmatched.length }}</span>
						</div>
						<p class="text-secondary m-0 text-xs">
							With findings in the last 14 days. Merge one into the person it belongs to, or keep it as it
							is (for example a local or service account).
						</p>
					</header>
					<article
						v-for="u of review.unmatched"
						:key="u.id"
						class="panel border-default @container rounded-lg border px-3 py-2.5"
						data-testid="uba-review-account"
					>
						<div class="flex flex-col gap-3 @3xl:flex-row @3xl:items-center">
							<IdentityCard :identity="u" :max-aliases="2" class="flex-1" />
							<div
								v-if="isAdmin"
								class="flex flex-wrap items-center gap-2 @3xl:shrink-0 @3xl:flex-nowrap"
							>
								<n-button size="small" quaternary :disabled="busy === u.id" @click="keep(u)">
									Keep as is
								</n-button>
								<!-- naive-ui sizes its select to 100% of its parent: the wrapper sets the width. -->
								<div class="min-w-0 flex-1 @3xl:w-64 @3xl:flex-none">
									<n-select
										v-model:value="targets[u.id]"
										size="small"
										filterable
										remote
										clearable
										placeholder="Merge into… (search a name)"
										:options="options[u.id] ?? []"
										:loading="searching === u.id"
										@search="q => search(u.id, q)"
									/>
								</div>
								<n-popconfirm @positive-click="merge(u.id, targets[u.id] ?? '')">
									<template #trigger>
										<n-button
											size="small"
											type="primary"
											secondary
											:disabled="!targets[u.id]"
											:loading="busy === u.id"
										>
											Merge
										</n-button>
									</template>
									Merge {{ label(u) }} into the selected identity? This moves its findings and risk.
								</n-popconfirm>
							</div>
						</div>
					</article>
				</div>

				<!-- Merges already asked for: status, from → into, who and when, and why one failed. -->
				<div
					v-if="review.merges.length || changePage > 1"
					class="flex flex-col gap-2.5"
					data-testid="uba-review-merges"
				>
					<header class="flex items-baseline gap-2">
						<span class="text-sm font-semibold">Recent identity changes</span>
					</header>
					<ul class="panel border-default @container m-0 list-none overflow-hidden rounded-lg border p-0">
						<li
							v-for="m of review.merges"
							:key="m.id"
							class="merge-row grid items-center gap-x-3 gap-y-1 px-3 py-2 @2xl:grid-cols-[96px_minmax(0,1fr)_auto]"
							data-testid="uba-review-merge"
						>
							<n-tag
								size="small"
								round
								:type="MERGE_STATUS[m.status].type"
								:bordered="false"
								class="justify-self-start"
							>
								<template #icon><Icon :name="MERGE_STATUS[m.status].icon" :size="12" /></template>
								{{ changeStatus(m) }}
							</n-tag>
							<span class="flex min-w-0 items-center gap-2 text-sm">
								<span
									class="text-secondary truncate font-mono text-xs"
									:title="m.from_name || m.from_identity"
								>
									{{ m.from_name || m.from_identity }}
								</span>
								<Icon name="carbon:arrow-right" :size="12" class="text-tertiary shrink-0" />
								<span class="truncate font-medium" :title="m.into_name || m.into_identity">
									{{ m.into_name || m.into_identity }}
								</span>
							</span>
							<span
								class="text-tertiary font-mono text-[11px] whitespace-nowrap"
								:title="
									m.requested_at ? String(formatDate(m.requested_at, dFormats.datetime)) : undefined
								"
							>
								{{ requested(m) }}
							</span>
							<div v-if="isAdmin && m.operation" class="col-span-full flex justify-end">
								<n-popconfirm
									v-if="m.operation === 'merge' && m.status === 'done' && m.alias_ids != null"
									@positive-click="undoMerge(m.id)"
								>
									<template #trigger>
										<n-button size="tiny" quaternary :loading="busy === m.id">Undo merge</n-button>
									</template>
									Restore {{ m.from_name || m.from_identity }} and return the UBA records moved by
									this merge? Later findings keep their recorded owner. If a conflicting edit prevents
									undo, you can still move aliases.
								</n-popconfirm>
								<UbaUnlinkAliases
									v-if="m.status === 'done'"
									:customer-code
									:owner-id="m.into_identity"
									:owner-name="m.into_name"
									:initial-ids="m.alias_ids"
									label="Unlink or move"
									@queued="load(true)"
								/>
								<n-button
									v-if="m.status === 'queued'"
									size="tiny"
									quaternary
									:loading="busy === m.id"
									@click="cancelChange(m.id)"
								>
									Cancel change
								</n-button>
							</div>
							<p v-if="m.error" class="text-error col-span-full m-0 text-xs @2xl:col-start-2">
								{{ m.error }}
							</p>
						</li>
					</ul>
					<div v-if="changePage > 1 || review.has_older_changes" class="flex items-center justify-end gap-2">
						<n-button size="tiny" :disabled="changePage === 1 || loading" @click="setPage(changePage - 1)">
							Newer changes
						</n-button>
						<n-button
							size="tiny"
							:disabled="!review.has_older_changes || loading"
							@click="setPage(changePage + 1)"
						>
							Older changes
						</n-button>
					</div>
				</div>
			</div>
		</n-spin>
	</UbaSection>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import type { UbaIdentityMerge, UbaIdentityReview, UbaIdentitySummary, UbaMergeCandidate } from "@/types/uba"
import { NButton, NPopconfirm, NSelect, NSpin, NTag, useMessage } from "naive-ui"
import { computed, onBeforeMount, onBeforeUnmount, reactive, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useAuthStore } from "@/stores/auth"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import { formatDate } from "@/utils/format"
import UbaError from "./UbaError.vue"
import UbaUnlinkAliases from "./UbaUnlinkAliases.vue"
import IdentityCard from "./ui/IdentityCard.vue"
import UbaSection from "./ui/UbaSection.vue"
import { identityLabel, identitySourceLabel, splitAlias } from "./utils"

const { customerCode } = defineProps<{ customerCode: string }>()

const POLL_MS = 10000
const message = useMessage()
const dFormats = useSettingsStore().dateFormat
const isAdmin = computed(() => useAuthStore().isAdmin)
const review = ref<UbaIdentityReview | null>(null)
const changePage = ref(1)
let loadRequest = 0
const loading = ref(false)
const error = ref<ApiError | null>(null)
const busy = ref<string | null>(null)
const searching = ref<string | null>(null)
const targets = reactive<Record<string, string | null>>({})
const options = reactive<Record<string, { label: string; value: string }[]>>({})
let poll: ReturnType<typeof setInterval> | null = null

const label = identityLabel

/** Where the shared alias was found and for how long: "Entra ID (directory sync) · for 6 days". */
function linkOrigin(c: UbaMergeCandidate): string {
	const source = identitySourceLabel(c.source)
	return c.first_seen ? `${source} · for ${dayjs(c.first_seen).fromNow(true)}` : source
}

async function undoMerge(id: string) {
	busy.value = id
	try {
		await Api.uba.undoIdentityMerge(customerCode, id)
		message.success("Undo queued.")
		load(true)
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Could not queue undo.")
	} finally {
		busy.value = null
	}
}

function requested(m: UbaIdentityMerge): string {
	return [
		m.requested_by,
		m.cancelled_by ? `cancelled by ${m.cancelled_by}` : null,
		m.requested_at ? dayjs(m.requested_at).fromNow() : null
	]
		.filter(Boolean)
		.join(" · ")
}

/** How a merge's status reads: an icon and a word, always with the colour. */
const MERGE_STATUS: Record<
	UbaIdentityMerge["status"],
	{ icon: string; label: string; type: "default" | "success" | "error" }
> = {
	queued: { icon: "carbon:time", label: "queued", type: "default" },
	done: { icon: "carbon:checkmark-filled", label: "merged", type: "success" },
	undone: { icon: "carbon:undo", label: "undone", type: "default" },
	cancelled: { icon: "carbon:close", label: "cancelled", type: "default" },
	error: { icon: "carbon:warning-filled", label: "failed", type: "error" }
}

function changeStatus(m: UbaIdentityMerge): string {
	if (m.status !== "done") return MERGE_STATUS[m.status].label
	return { merge: "merged", undo: "restored", unlink: "unlinked", reassign: "moved" }[m.operation || "merge"]
}

function load(quiet = false) {
	const request = ++loadRequest
	if (!quiet) loading.value = true
	error.value = null
	Api.uba
		.getIdentityReview(customerCode, false, undefined, changePage.value)
		.then(res => {
			if (request !== loadRequest) return
			review.value = res.data
			const queued = res.data.merges.some(m => m.status === "queued")
			if (queued && !poll) poll = setInterval(load, POLL_MS, true)
			if (!queued && poll) {
				clearInterval(poll)
				poll = null
			}
		})
		.catch((err: ApiError) => {
			if (request === loadRequest) error.value = err
		})
		.finally(() => {
			if (request === loadRequest) loading.value = false
		})
}

function setPage(page: number) {
	changePage.value = page
	load()
}

function search(identityId: string, q: string) {
	if (q.trim().length < 2) return
	searching.value = identityId
	Api.uba
		.searchIdentities(customerCode, q.trim())
		.then(res => {
			options[identityId] = res.data.identities
				.filter(i => i.id !== identityId)
				.map(i => ({ label: `${identityLabel(i)}${i.shadow ? " (learned)" : ""}`, value: i.id }))
		})
		.finally(() => {
			searching.value = null
		})
}

async function cancelChange(id: string) {
	busy.value = id
	try {
		await Api.uba.cancelIdentityChange(customerCode, id)
		message.success("Change cancelled.")
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Could not cancel the change.")
	} finally {
		busy.value = null
		load(true)
	}
}

function merge(identityId: string, into: string) {
	busy.value = identityId
	Api.uba
		.mergeIdentity(customerCode, identityId, into)
		.then(() => {
			message.success("Merge queued: UBA runs it within a minute.")
			load(true)
		})
		.catch((err: ApiError) => {
			message.error(getApiErrorMessage(err) || "Queuing the merge failed")
		})
		.finally(() => {
			busy.value = null
		})
}

function dismiss(c: UbaMergeCandidate) {
	busy.value = c.identity.id
	Api.uba
		.dismissMergeCandidate(customerCode, c.id)
		.then(() => load(true))
		.catch((err: ApiError) => {
			message.error(getApiErrorMessage(err) || "Dismissing failed")
		})
		.finally(() => {
			busy.value = null
		})
}

function keep(u: UbaIdentitySummary) {
	busy.value = u.id
	Api.uba
		.markIdentityReviewed(customerCode, u.id)
		.then(() => load(true))
		.catch((err: ApiError) => {
			message.error(getApiErrorMessage(err) || "Marking the account failed")
		})
		.finally(() => {
			busy.value = null
		})
}

onBeforeMount(() => load())
watch(
	() => customerCode,
	() => {
		review.value = null
		setPage(1)
	}
)
onBeforeUnmount(() => {
	loadRequest++
	if (poll) clearInterval(poll)
})
</script>

<style scoped>
.panel {
	background-color: var(--bg-secondary-color);
}

.count {
	padding: 0 6px;
	border-radius: 999px;
	color: var(--fg-secondary-color);
	background-color: var(--hover-color);
}

.pair-head {
	background-color: var(--bg-default-color);
}

.shared-alias {
	color: var(--primary-color);
}

.shared-type {
	padding: 0 5px;
	border-radius: 4px;
	line-height: 1.6;
	background-color: rgb(var(--primary-color-rgb) / 0.12);
}

.merge-arrow {
	justify-self: start;
	color: var(--fg-secondary-color);
	border: 1px solid var(--border-color);
	background-color: var(--bg-default-color);
}

.merge-row + .merge-row {
	border-top: 1px solid var(--border-color);
}
</style>
