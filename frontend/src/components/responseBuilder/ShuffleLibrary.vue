<template>
	<section class="rb-shl" :aria-labelledby="`${uid}-toggle`" data-test="shuffle-library">
		<button
			:id="`${uid}-toggle`"
			type="button"
			class="rb-shl-toggle"
			:aria-expanded="open ? 'true' : 'false'"
			:aria-controls="`${uid}-body`"
			data-test="shuffle-library-toggle"
			@click="toggle"
		>
			<Icon :name="open ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
			Shuffle library (all apps)
			<span class="rb-shl-hint">Every app Shuffle offers, not only the ones in this customer's Shuffle</span>
		</button>

		<div v-if="open" :id="`${uid}-body`" class="rb-shl-body">
			<div v-if="!customer" class="rb-shl-empty rb-shl-no-customer">
				<p class="rb-shl-no-customer-text" data-test="shuffle-library-no-customer">{{ noCustomerText }}</p>
				<button
					v-if="openRunInputs"
					type="button"
					class="rb-shl-btn"
					data-test="shuffle-library-open-run-inputs"
					@click="openRunInputs()"
				>
					<Icon name="carbon:play-filled-alt" :size="12" />
					Open Start · run inputs
				</button>
			</div>
			<p v-else-if="libraryOff" class="rb-shl-empty" role="status" data-test="shuffle-library-off">{{ LIBRARY_OFF_TEXT }}</p>
			<template v-else>
				<div class="rb-shl-search">
					<Icon name="carbon:search" :size="14" />
					<input
						v-model="query"
						type="search"
						class="rb-shl-input"
						:maxlength="LIBRARY_QUERY_MAX"
						aria-label="Search the Shuffle library"
						:aria-describedby="atLimit ? `${uid}-limit` : undefined"
						placeholder="Search the Shuffle library (name or category)"
						data-test="shuffle-library-search"
						@keydown.enter.prevent="applyNow"
					/>
				</div>
				<p v-if="atLimit" :id="`${uid}-limit`" class="rb-shl-limit" data-test="shuffle-library-query-limit">{{ QUERY_LIMIT_TEXT }}</p>

				<div class="rb-shl-filters" data-test="shuffle-library-filters">
					<div class="rb-shl-filter" data-test="shuffle-library-category">
						<span class="rb-shl-filter-label">Category</span>
						<n-select
							size="small"
							v-bind="WIDE_SELECT"
							filterable
							clearable
							placeholder="Any category"
							:options="categoryOptions"
							:value="category"
							:input-props="{ 'aria-label': 'Filter the Shuffle library by category' }"
							@update:value="(v: unknown) => setFilter('category', v)"
						/>
					</div>
					<div class="rb-shl-filter" data-test="shuffle-library-label">
						<span class="rb-shl-filter-label">Action label</span>
						<n-select
							size="small"
							v-bind="WIDE_SELECT"
							filterable
							clearable
							placeholder="Any action label"
							:options="labelOptions"
							:value="label"
							:input-props="{ 'aria-label': 'Filter the Shuffle library by action label' }"
							@update:value="(v: unknown) => setFilter('label', v)"
						/>
					</div>
				</div>

				<div v-if="error" class="rb-shl-error" role="alert" data-test="shuffle-library-error" :data-kind="errorKind ?? undefined">
					<span v-if="errorKind === 'busy'">{{ visibleText(error) }}</span>
					<span v-else>Couldn't read the Shuffle library: {{ visibleText(error) }}</span>
					<button type="button" class="rb-shl-btn" data-test="shuffle-library-retry" @click="refetch">
						<Icon name="carbon:renew" :size="12" />
						Try again
					</button>
				</div>
				<!-- SB-1: a shared org: the server's fixed text says why no app reads as installed. SB-14D: so does an org
				     whose family Shuffle couldn't confirm (retryable) -->
				<p
					v-if="installedUnknown || orgShared"
					class="rb-shl-note"
					data-test="shuffle-library-installed-unknown"
					:data-shared="orgShared ? 'true' : undefined"
					:data-unconfirmed="!orgShared && unconfirmedNote ? 'true' : undefined"
				>
					{{ orgShared ? visibleText(sharedText) : unconfirmedNote ? visibleText(unconfirmedNote) : INSTALLED_UNKNOWN_TEXT }}
				</p>
				<!-- SH11: CoPilot's copy of the library is still being read: how much of it the search covers -->
				<p v-if="partialText" class="rb-shl-note" role="status" data-test="shuffle-library-partial">{{ partialText }}</p>

				<div v-if="apps.length" class="rb-shl-results" role="list" :aria-busy="loading ? 'true' : 'false'">
					<div v-for="(row, i) in apps" :key="row.libraryId" class="rb-shl-row" role="listitem" :data-library-id="row.libraryId">
						<div class="rb-shl-row-head">
							<span class="rb-shl-name">{{ visibleText(row.name) }}</span>
							<!-- SB-1: a shared org's installed flags are unknown, whatever an earlier page said -->
							<span v-if="orgShared" class="rb-shl-tag tag-missing" data-test="shuffle-library-installed-unknown-tag">{{ SHARED_TAG }}</span>
							<button
								v-else-if="row.installed"
								type="button"
								class="rb-shl-tag tag-installed"
								data-test="shuffle-library-installed"
								@click="emit('jump', row.appId, row.name)"
							>
								<Icon name="carbon:checkmark" :size="12" />
								In this customer's Shuffle
							</button>
							<span v-else class="rb-shl-tag tag-missing" data-test="shuffle-library-not-activated">Not activated</span>
							<span v-if="row.actionsCount !== null" class="rb-shl-count">· {{ actionsText(row.actionsCount) }}</span>
						</div>
						<p v-if="row.categories.length" class="rb-shl-cats">{{ visibleText(row.categories.join(", ")) }}</p>
						<p v-if="row.labels.length" class="rb-shl-cats" data-test="shuffle-library-labels">
							Action labels: {{ visibleText(row.labels.join(", ")) }}
						</p>
						<p v-if="row.description" class="rb-shl-desc">{{ visibleText(row.description) }}</p>

						<!-- SB-1: a refused org's actions are never read: no toggle (the note says why), but an open one can close -->
						<div v-if="!orgRefused || previewOpen[row.libraryId]" class="rb-shl-actions">
							<button
								type="button"
								class="rb-shl-btn"
								:aria-expanded="previewOpen[row.libraryId] ? 'true' : 'false'"
								:aria-controls="`${uid}-pv-${i}`"
								:aria-label="`${previewOpen[row.libraryId] ? 'Hide' : 'Show'} the actions of ${visibleText(row.name)}`"
								data-test="shuffle-library-preview-toggle"
								@click="togglePreview(row)"
							>
								<Icon :name="previewOpen[row.libraryId] ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="12" />
								{{ previewOpen[row.libraryId] ? "Hide actions" : "Show actions" }}
							</button>
						</div>
						<ShuffleLibraryPreview
							v-if="previewOpen[row.libraryId]"
							:id="`${uid}-pv-${i}`"
							:state="shownPreview(row)"
							:installed="row.installed"
							:actions-unread="unreadOf(row)"
							@retry="retryPreview(row)"
						/>

						<ShuffleCredentialSetup
							v-if="row.installed && !orgShared && credentialOf(row).needed"
							:app-name="row.name"
							:url="credentialOf(row).url"
						/>
						<!-- SB-8D: re-read the customer's Shuffle credentials (analysts too: no admin gate) -->
						<ShuffleCredentialRecheck
							v-if="row.installed && !orgShared"
							:catalog="props.catalog"
							:needed="credentialOf(row).needed"
							:app-id="credentialOf(row).appId"
						/>

						<!-- SB-1: no app is added to or removed from an org another customer shares (admins included) -->
						<template v-if="!orgShared">
							<template v-if="row.installed">
								<template v-if="isAdmin">
									<div
										v-if="removing && removing.id === row.libraryId"
										class="rb-shl-confirm"
										role="group"
										:aria-label="`Remove ${visibleText(row.name)} from Shuffle`"
										data-test="shuffle-library-deactivate-confirm"
										@keydown.esc.prevent.stop="cancelDeactivate(row)"
									>
										<template v-if="removing.inUse">
											<p class="rb-shl-confirm-text" data-test="shuffle-library-in-use-message">{{ visibleText(removing.message ?? IN_USE_FALLBACK) }}</p>
											<ul v-if="removing.inUse.length" class="rb-shl-in-use" data-test="shuffle-library-in-use">
												<li v-for="(n, j) in removing.inUse" :key="j">{{ visibleText(n) }}</li>
											</ul>
											<div class="rb-shl-actions">
												<button
													ref="removeCancelRef"
													type="button"
													class="rb-shl-btn"
													data-test="shuffle-library-deactivate-cancel"
													@click="cancelDeactivate(row)"
												>
													Cancel
												</button>
												<button type="button" class="rb-shl-btn danger" data-test="shuffle-library-remove-anyway" @click="deactivate(row, true)">
													Remove anyway
												</button>
											</div>
										</template>
										<template v-else>
											<p class="rb-shl-confirm-text">{{ deactivateConfirmText(visibleText(row.name), visibleText(customer)) }}</p>
											<div class="rb-shl-actions">
												<button
													ref="removeCancelRef"
													type="button"
													class="rb-shl-btn"
													data-test="shuffle-library-deactivate-cancel"
													@click="cancelDeactivate(row)"
												>
													Cancel
												</button>
												<button type="button" class="rb-shl-btn danger" data-test="shuffle-library-confirm-deactivate" @click="deactivate(row, false)">
													Remove
												</button>
											</div>
										</template>
									</div>
									<div v-else class="rb-shl-actions">
										<button
											type="button"
											class="rb-shl-btn danger"
											:aria-disabled="isDeactivating(row) ? 'true' : undefined"
											:aria-label="`Remove ${visibleText(row.name)} from Shuffle`"
											data-test="shuffle-library-deactivate"
											@click="askDeactivate(row)"
										>
											<Icon v-if="isDeactivating(row)" name="carbon:circle-dash" :size="12" class="rb-shl-spin" />
											<Icon v-else name="carbon:trash-can" :size="12" />
											{{ isDeactivating(row) ? "Removing" : "Remove from Shuffle" }}
										</button>
									</div>
								</template>
							</template>
							<template v-else>
								<div
									v-if="confirming === row.libraryId"
									class="rb-shl-confirm"
									role="group"
									:aria-label="`Activate ${visibleText(row.name)} in Shuffle`"
									data-test="shuffle-library-confirm"
									@keydown.esc.prevent.stop="cancelActivate(row)"
								>
									<p class="rb-shl-confirm-text">{{ activateConfirmText(visibleText(row.name), visibleText(customer)) }}</p>
									<div class="rb-shl-actions">
										<button ref="cancelRef" type="button" class="rb-shl-btn" data-test="shuffle-library-cancel" @click="cancelActivate(row)">
											Cancel
										</button>
										<button type="button" class="rb-shl-btn primary" data-test="shuffle-library-confirm-activate" @click="activate(row)">
											Activate
										</button>
									</div>
								</div>
								<div v-else-if="isAdmin" class="rb-shl-actions">
									<button
										type="button"
										class="rb-shl-btn primary"
										:aria-disabled="isActivating(row) ? 'true' : undefined"
										data-test="shuffle-library-activate"
										@click="askActivate(row)"
									>
										<Icon v-if="isActivating(row)" name="carbon:circle-dash" :size="12" class="rb-shl-spin" />
										<Icon v-else name="carbon:add" :size="12" />
										{{ isActivating(row) ? "Activating" : "Activate in Shuffle" }}
									</button>
								</div>
								<p v-else class="rb-shl-ask" data-test="shuffle-library-ask-admin">Ask an admin to activate this app</p>
							</template>
						</template>

						<p v-if="rowStatus[row.libraryId]" class="rb-shl-ok" role="status" tabindex="-1" data-test="shuffle-library-status">
							{{ visibleText(rowStatus[row.libraryId]) }}
						</p>
						<p v-if="rowError[row.libraryId]" class="rb-shl-row-err" role="alert" tabindex="-1" data-test="shuffle-library-row-error">
							{{ visibleText(rowError[row.libraryId]) }}
						</p>
					</div>
				</div>
				<p v-else-if="!loading && !error" class="rb-shl-empty" data-test="shuffle-library-empty">
					{{ appliedQuery || category || label ? "No Shuffle app matches" : "The Shuffle library lists no app" }}
				</p>

				<div class="rb-shl-foot" role="status" aria-live="polite" data-test="shuffle-library-foot">
					<span v-if="loading" class="rb-shl-loading">
						<Icon name="carbon:circle-dash" :size="12" class="rb-shl-spin" />
						Loading
					</span>
					<span v-if="total !== null && apps.length" class="rb-shl-shown" data-test="shuffle-library-shown">
						Showing {{ apps.length.toLocaleString() }} of {{ total.toLocaleString() }}
					</span>
					<span v-if="filtersText" class="rb-shl-active-filters" data-test="shuffle-library-active-filters">{{ filtersText }}</span>
					<span v-if="leftOut" class="rb-shl-left-out" data-test="shuffle-library-left-out">{{ COPILOT_COVERED_TEXT }}</span>
				</div>
				<button v-if="hasMore && !loading" type="button" class="rb-shl-btn rb-shl-more" data-test="shuffle-library-more" @click="loadMore">
					Load more
				</button>
			</template>
		</div>
	</section>
</template>

<script setup lang="ts">
import type { FacetCount, LibraryAppView, LibraryPreview } from "./shuffleLibrary"
// SH8: Shuffle's whole public library on the Shuffle app page, beside the apps already in the customer's org. Asked
// only once opened; searched (debounced) and paged by the server. An installed app jumps to its actions; an admin may
// add a missing one to the customer's Shuffle org (confirmed in the row, the server deciding), anyone else is told to
// ask an admin. A credential is never entered here: an installed app that needs one links to Shuffle's own page.
// SH9: filtered by category and action label (the server's facet counts), each app's actions previewed before it is
// activated (read once per customer and app), an admin may remove an installed app (saved playbooks that use it are
// named, and removing it anyway is a second explicit step), and the library's busy, failed and turned-off states.
// Every string from Shuffle is a text node (visibleText); the app images are never fetched.
import type { CatalogHandle } from "./useCatalog"
import { NSelect, useMessage } from "naive-ui"
import { computed, nextTick, onBeforeUnmount, reactive, ref, useId, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useAuthStore } from "@/stores/auth"
import { SHUFFLE_CUSTOMER_WHERE, shuffleShared } from "./catalog"
import { WIDE_SELECT } from "./selectMenu"
import { isOrgUnconfirmed, SHARED_ORG_CODE, SHARED_ORG_TEXT, sharedOrgRefusal } from "./shuffle"
import ShuffleCredentialRecheck from "./ShuffleCredentialRecheck.vue"
import ShuffleCredentialSetup from "./ShuffleCredentialSetup.vue"
import {
	activateConfirmText,
	clampQuery,
	COPILOT_COVERED_TEXT,
	credentialSetup,
	deactivateConfirmText,
	facetOptions,
	httpStatus,
	INSTALLED_UNKNOWN_TEXT,
	installedCatalogueApp,
	LIBRARY_BUSY_TEXT,
	LIBRARY_OFF_TEXT,
	LIBRARY_QUERY_MAX,
	libraryConflict,
	libraryFailure,
	libraryPage,
	libraryPreview,
	mergeLibrary,
	nextPage,
	partialLibraryText,
	QUERY_LIMIT_TEXT,
	removedText,
	SHARED_TAG
} from "./shuffleLibrary"
import ShuffleLibraryPreview from "./ShuffleLibraryPreview.vue"
import { visibleText } from "./untrustedText"
import { REQUEST_TIMEOUT_MS, sourceErrorText } from "./useCatalog"

const props = withDefaults(
	defineProps<{
		catalog: CatalogHandle
		/** SH11: opens the Start block's run inputs, where the customer is set; null: not offered. */
		openRunInputs?: (() => void) | null
	}>(),
	{ openRunInputs: null }
)
const emit = defineEmits<{ (e: "jump", appId: string | null, name: string): void }>()

/** How long typing waits before the library is searched. */
const DEBOUNCE_MS = 300
const REQUEST = { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS }
/** Said when an in_use refusal carries no message of its own. */
const IN_USE_FALLBACK = "Saved playbooks use this app; remove it anyway only if they no longer need it"
const PREVIEW_FAILED = "this app's actions could not be read"

interface PreviewState {
	/** Which read this is: a later read of the same app (after an activate or remove) wins over an older one. */
	token?: number
	loading: boolean
	error: string | null
	preview: LibraryPreview | null
	/** SB-1: the org is shared with another customer, so the actions aren't read: the server's fixed text. */
	shared?: string | null
}

let message: ReturnType<typeof useMessage> | null = null
try {
	message = useMessage()
} catch {
	message = null
}
const store = useAuthStore()
/** What is shown only: the server refuses a non-admin's activation or removal (403) whatever this says. */
const isAdmin = computed(() => store.isAdmin === true)

const uid = `rb-shl-${useId()}`
const open = ref(false)
const query = ref("")
const appliedQuery = ref("")
/** SH9: the category and action-label filters (null: any). */
const category = ref<string | null>(null)
const label = ref<string | null>(null)
const facets = ref<{ categories: FacetCount[]; labels: FacetCount[] }>({ categories: [], labels: [] })
const apps = ref<LibraryAppView[]>([])
const total = ref<number | null>(null)
const hasMore = ref(false)
const loading = ref(false)
const error = ref<string | null>(null)
/** How the read failed: busy (a 503, said in the server's words alone) or failed (the rest). */
const errorKind = ref<"busy" | "failed" | null>(null)
/** The deployment turned the library off (the route's 404): nothing to search. */
const libraryOff = ref(false)
/** The customer's Shuffle couldn't list its apps: "Not activated" may be wrong. */
const installedUnknown = ref(false)
/** SB-1: why, as the server said it (a fixed text), for the shared-org line. */
const installedNote = ref<string | null>(null)
/** Rows left out so far because CoPilot covers them (TheHive, IRIS). */
const leftOut = ref(0)
/** SH11: the public library's size and whether CoPilot's copy of it is partial (the last answer's). */
const libraryTotal = ref<number | null>(null)
const libraryPartial = ref(false)
/**
 * SH11: how many apps CoPilot's copy holds, from the last unfiltered answer (its total). Kept across customers: the
 * copy is the deployment's, not the org's. Said only while an unfiltered list is (re)read: the copy grows about every
 * 15 minutes, so a size from an earlier answer is never given as the size behind a search.
 */
const copyCount = ref<number | null>(null)
/** The search and filters the rows shown (or being read) are for; null: nothing asked for this customer yet. */
let rowsKey: string | null = null
/** The page the last answer was asked for (null: the first) and the page the server said it answered. */
let requestedPage: number | null = null
let answeredPage: number | null = null
/** Bumped by every request (and a reset): an older answer is dropped. */
let gen = 0
let timer: ReturnType<typeof setTimeout> | null = null
const confirming = ref<string | null>(null)
const cancelRef = ref<HTMLButtonElement[] | HTMLButtonElement | null>(null)
/** SH9: the removal being confirmed (by library id); `inUse` once the server named the playbooks that use the app. */
const removing = ref<{ id: string; inUse: string[] | null; message: string | null } | null>(null)
const removeCancelRef = ref<HTMLButtonElement[] | HTMLButtonElement | null>(null)
/** Activations and removals in flight, by customer and library id: another customer's row never reads as busy. */
const activating = reactive<Record<string, boolean>>({})
const deactivating = reactive<Record<string, boolean>>({})
const rowStatus = reactive<Record<string, string>>({})
const rowError = reactive<Record<string, string>>({})
/** SH9: which rows show their actions (by library id), and the previews read, by customer and library id. */
const previewOpen = reactive<Record<string, boolean>>({})
const previews = reactive<Record<string, PreviewState>>({})
/** Numbers each preview read (PreviewState.token). */
let previewSeq = 0

const customer = computed(() => props.catalog.shuffleCustomer.value)
/** SB-1: what this customer's status says of a shared organization (null: not shared, or not read yet). */
const statusShared = computed(() => shuffleShared(props.catalog.sources.value.shuffle))
/** SB-1: the customer a library change or preview was refused for because its org is shared (a 409 said so). */
const sharedRefusedFor = ref<string | null>(null)
/** SB-1: the org is shared (either mode): no app is added or removed, and no installed flag is known. */
const orgShared = computed(() => !!customer.value && (!!statusShared.value || sharedRefusedFor.value === customer.value))
/** SB-1: the org is shared and CoPilot won't use it for this customer: no preview is asked for either. */
const orgRefused = computed(
	() => !!customer.value && ((!!statusShared.value && !statusShared.value.usable) || sharedRefusedFor.value === customer.value)
)
/** SB-1: the one line said for a shared org: the server's words, else the frontend's copy of them. */
const sharedText = computed(() => {
	// opt-in mode: the status's own words (CoPilot still runs its apps), never a note saying the org isn't used
	if (statusShared.value?.usable && !sharedRefusedFor.value) return statusShared.value.text
	return installedNote.value || statusShared.value?.text || SHARED_ORG_TEXT
})
/**
 * SB-14D: the server's note when it couldn't confirm the org has no sub-organizations (retryable): said as sent in place
 * of the generic "couldn't list its apps" line. Null for any other note.
 */
const unconfirmedNote = computed(() => (isOrgUnconfirmed(installedNote.value) ? installedNote.value : null))
const catalogueApps = computed(() => props.catalog.sources.value.shuffle?.data?.catalogue?.apps ?? null)
const categoryOptions = computed(() => facetOptions(facets.value.categories, category.value))
const labelOptions = computed(() => facetOptions(facets.value.labels, label.value))
const atLimit = computed(() => query.value.length >= LIBRARY_QUERY_MAX)
/** The filters in force, whole (a select's trigger may narrow a long value). */
const filtersText = computed(() => {
	const parts: string[] = []
	if (category.value) parts.push(`Category: ${visibleText(category.value)}`)
	if (label.value) parts.push(`Action label: ${visibleText(label.value)}`)
	return parts.length ? `Filtered by ${parts.join(" · ")}` : ""
})

function activationKey(code: string, libraryId: string): string {
	return `${code}\u0000${libraryId}`
}
function isActivating(row: LibraryAppView): boolean {
	const code = customer.value
	return !!code && !!activating[activationKey(code, row.libraryId)]
}
function isDeactivating(row: LibraryAppView): boolean {
	const code = customer.value
	return !!code && !!deactivating[activationKey(code, row.libraryId)]
}

function actionsText(n: number): string {
	return `${n.toLocaleString()} ${n === 1 ? "action" : "actions"}`
}

/** SH11: said while no customer is known, with where one comes from. */
const noCustomerText = `Pick a customer to search the Shuffle library: ${SHUFFLE_CUSTOMER_WHERE}`

/** Whether a search or filter is in force (the answer's total is then not the copy's size). */
function filtered(): boolean {
	return !!(appliedQuery.value || category.value || label.value)
}
/** SH11: the partial copy's numbers from one answer. */
function notePartial(p: { total: number | null; libraryTotal: number | null; libraryPartial: boolean }) {
	libraryTotal.value = p.libraryTotal
	libraryPartial.value = p.libraryPartial
	if (!p.libraryPartial) copyCount.value = null
	else if (!filtered() && p.total !== null) copyCount.value = p.total
}
/**
 * SH11: the copy's line ("" when it is whole, or its size unknown). Unfiltered, N is this answer's total (the copy's
 * last known size while the list is read again, so a reset never reads as a search). Filtered, a search's answer
 * doesn't say the copy's size, so N is left out (the line says "Search covers part of" the library).
 */
const partialText = computed(() => {
	const isFiltered = filtered()
	return partialLibraryText({
		partial: libraryPartial.value,
		libraryTotal: libraryTotal.value,
		held: isFiltered ? null : (total.value ?? copyCount.value),
		filtered: isFiltered
	})
})

/** The search and filters as one key: the rows shown are for exactly these. */
function keyOf(): string {
	return JSON.stringify([appliedQuery.value, category.value, label.value])
}

function clearRowState() {
	for (const k of Object.keys(rowStatus)) delete rowStatus[k]
	for (const k of Object.keys(rowError)) delete rowError[k]
	confirming.value = null
	removing.value = null
}

/** SB-25D: an installed row whose catalogue app's actions CoPilot didn't read (the org has more apps than it reads). */
function unreadOf(row: LibraryAppView): boolean {
	return row.installed && installedCatalogueApp(catalogueApps.value, row.appId, row.name)?.actions_unread === true
}

/** An installed row's credential: needed when the catalogue app requires one and none is saved. */
function credentialOf(row: LibraryAppView): { needed: boolean; url: string | null; appId: string | null } {
	const app = installedCatalogueApp(catalogueApps.value, row.appId, row.name)
	if (!app) return { needed: false, url: null, appId: null }
	const setup = credentialSetup({ credentialRequired: app.credential_required, credentials: app.credentials, credentialSetupUrl: app.credential_setup_url })
	return { needed: setup.needed, url: typeof app.credential_setup_url === "string" ? app.credential_setup_url : null, appId: app.app_id ?? null }
}

/** One page of the library; `reset` starts again from the first page. */
async function fetchPage(reset: boolean): Promise<void> {
	const code = customer.value
	if (!code) return
	const g = ++gen
	const page = reset ? null : nextPage(answeredPage, requestedPage)
	if (reset) {
		apps.value = []
		total.value = null
		hasMore.value = false
		requestedPage = null
		answeredPage = null
		leftOut.value = 0
		rowsKey = keyOf()
		clearRowState()
	}
	loading.value = true
	error.value = null
	errorKind.value = null
	try {
		const opts: { q: string; page: number | null; category?: string; label?: string } = { q: appliedQuery.value, page }
		if (category.value) opts.category = category.value
		if (label.value) opts.label = label.value
		const res = await Api.playbooks.shuffleLibrary(code, opts, REQUEST)
		if (g !== gen) return
		const data: unknown = res?.data
		if (data && typeof data === "object" && (data as { success?: unknown }).success === false) {
			const msg = (data as { message?: unknown }).message
			error.value = typeof msg === "string" && msg.trim() ? msg : "the Shuffle library could not be read"
			errorKind.value = "failed"
			return
		}
		const p = libraryPage(data)
		libraryOff.value = false
		apps.value = reset ? mergeLibrary([], p.apps) : mergeLibrary(apps.value, p.apps)
		total.value = p.total
		hasMore.value = p.hasMore
		leftOut.value = (reset ? 0 : leftOut.value) + p.leftOut
		facets.value = p.facets
		installedUnknown.value = reset ? p.installedUnknown : installedUnknown.value || p.installedUnknown
		installedNote.value = p.installedNote ?? (reset ? null : installedNote.value)
		// SB-1: a page that knows the installed flags again: an earlier refusal no longer holds
		if (!p.installedUnknown) sharedRefusedFor.value = null
		notePartial(p)
		requestedPage = page
		answeredPage = p.page
	} catch (err) {
		if (g !== gen) return
		const kind = libraryFailure(err)
		if (kind === "off") {
			// the deployment turned the library off: nothing to search, and no retry offered
			libraryOff.value = true
			apps.value = []
			hasMore.value = false
			total.value = null
			libraryPartial.value = false
			libraryTotal.value = null
			return
		}
		// no timer: a busy library is asked again only when the analyst says so
		error.value = sourceErrorText(err, kind === "busy" ? LIBRARY_BUSY_TEXT : "the Shuffle library could not be read")
		errorKind.value = kind
	} finally {
		if (g === gen) loading.value = false
	}
}

/**
 * The first page read again without clearing the list: the rows it lists are updated where they are, the others
 * (later pages) kept, the paging unchanged (an app's activation never changes which apps the library matches). A
 * failure keeps the list as it was: the changed row already says what happened.
 */
async function refreshInPlace(): Promise<void> {
	const code = customer.value
	if (!code) return
	const g = ++gen
	const key = rowsKey
	loading.value = true
	try {
		const opts: { q: string; page: number | null; category?: string; label?: string } = { q: appliedQuery.value, page: null }
		if (category.value) opts.category = category.value
		if (label.value) opts.label = label.value
		const res = await Api.playbooks.shuffleLibrary(code, opts, REQUEST)
		if (g !== gen || key !== rowsKey) return
		const data: unknown = res?.data
		if (data && typeof data === "object" && (data as { success?: unknown }).success === false) return
		const p = libraryPage(data)
		const fresh = new Map(p.apps.map(a => [a.libraryId, a]))
		apps.value = apps.value.map(a => fresh.get(a.libraryId) ?? a)
		if (p.total !== null) total.value = p.total
		facets.value = p.facets
		installedUnknown.value = p.installedUnknown
		installedNote.value = p.installedNote
		if (!p.installedUnknown) sharedRefusedFor.value = null
		notePartial(p)
	} catch {
		// the list stays as it was
	} finally {
		if (g === gen) loading.value = false
	}
}

function refetch() {
	// a failed "Load more" retries that page; a failed first page starts again
	fetchPage(!apps.value.length)
}
function loadMore() {
	if (hasMore.value && !loading.value) fetchPage(false)
}
function clearTimer() {
	if (timer) clearTimeout(timer)
	timer = null
}
function toggle() {
	open.value = !open.value
	if (!open.value) {
		clearTimer()
		return
	}
	// the box may hold a search typed just before closing: the rows shown are always for what it says
	appliedQuery.value = query.value.trim()
	if (rowsKey !== keyOf() || (!apps.value.length && !loading.value)) fetchPage(true)
}
function applyNow() {
	clearTimer()
	if (query.value.trim() === appliedQuery.value) return
	appliedQuery.value = query.value.trim()
	if (open.value) fetchPage(true)
}

/** SH9: a category or label picked (null: cleared): the first page again, the list replaced. */
function setFilter(which: "category" | "label", v: unknown) {
	const next = typeof v === "string" && v.trim() ? v : null
	const target = which === "category" ? category : label
	if (target.value === next) return
	target.value = next
	// a search still waiting on its pause goes with the filter, in one request
	clearTimer()
	appliedQuery.value = query.value.trim()
	if (open.value) fetchPage(true)
}

watch(query, q => {
	clearTimer()
	if (q.length > LIBRARY_QUERY_MAX) {
		// a pasted text past the server's search limit is clamped; the watch runs again with it
		query.value = clampQuery(q)
		return
	}
	// clearing applies at once; typing waits for a pause
	if (!q.trim()) applyNow()
	else timer = setTimeout(applyNow, DEBOUNCE_MS)
})

// another customer: its own library answer (installed differs per org); asked again only while open. The filters
// stay: the library's hits don't depend on the org.
watch(customer, () => {
	gen++
	apps.value = []
	total.value = null
	hasMore.value = false
	error.value = null
	errorKind.value = null
	libraryOff.value = false
	installedUnknown.value = false
	installedNote.value = null
	libraryPartial.value = false
	libraryTotal.value = null
	loading.value = false
	leftOut.value = 0
	rowsKey = null
	clearRowState()
	for (const k of Object.keys(previewOpen)) delete previewOpen[k]
	if (open.value) fetchPage(true)
})

// --- SH9: an app's actions, before it is activated ---------------------------------------------------------------

function previewOf(row: LibraryAppView): PreviewState | null {
	const code = customer.value
	return code ? (previews[activationKey(code, row.libraryId)] ?? null) : null
}

/** Reads a row's preview once per customer and app (a failure is not kept as an answer: Try again reads it again). */
async function loadPreview(row: LibraryAppView): Promise<void> {
	const code = customer.value
	if (!code) return
	const key = activationKey(code, row.libraryId)
	const cur = previews[key]
	// a preview kept as "shared" holds only while the org is still refused
	if (cur && (cur.preview || cur.loading || (cur.shared && orgRefused.value))) return
	// SB-1: a shared org's apps are never read for this customer: said at once, nothing asked
	if (orgRefused.value) {
		previews[key] = { token: ++previewSeq, loading: false, error: null, preview: null, shared: sharedText.value }
		return
	}
	const token = ++previewSeq
	previews[key] = { token, loading: true, error: null, preview: null }
	// an older read of the same app (forgotten after an activate or remove) never overwrites this one
	const settle = (state: Omit<PreviewState, "token">) => {
		if (previews[key]?.token === token) previews[key] = { token, ...state }
	}
	try {
		const res = await Api.playbooks.shuffleLibraryPreview(row.libraryId, code, REQUEST)
		const data: unknown = res?.data
		if (data && typeof data === "object" && (data as { success?: unknown }).success === false) {
			const msg = (data as { message?: unknown }).message
			settle({ loading: false, error: typeof msg === "string" && msg.trim() ? msg : PREVIEW_FAILED, preview: null })
			return
		}
		const preview = libraryPreview(data)
		settle(preview ? { loading: false, error: null, preview } : { loading: false, error: PREVIEW_FAILED, preview: null })
	} catch (err) {
		const sharedMsg = sharedOrgRefusal(err)
		if (sharedMsg) {
			settle({ loading: false, error: null, preview: null, shared: sharedMsg })
			sharedFound(code)
			return
		}
		settle({ loading: false, error: sourceErrorText(err, PREVIEW_FAILED), preview: null })
	}
}
/** What an opened row shows: its preview, else loading (the read starts as it opens). */
function shownPreview(row: LibraryAppView): PreviewState {
	return previewOf(row) ?? { loading: true, error: null, preview: null }
}
function togglePreview(row: LibraryAppView) {
	const show = !previewOpen[row.libraryId]
	previewOpen[row.libraryId] = show
	if (show) loadPreview(row)
}
function retryPreview(row: LibraryAppView) {
	const code = customer.value
	if (!code) return
	const cur = previews[activationKey(code, row.libraryId)]
	if (cur && !cur.loading && !cur.preview) delete previews[activationKey(code, row.libraryId)]
	loadPreview(row)
}
/**
 * SB-1: a 409 said this customer's org is shared (it became so while the page was open): every surface follows,
 * since the catalogue is read again (its status then says shared), and no row keeps an installed flag.
 */
function sharedFound(code: string) {
	sharedRefusedFor.value = code
	props.catalog.reload("shuffle")
}

// SB-1: the org is no longer refused (its own org now, or the opt-in mode): previews kept as "shared" are read again
watch(orgRefused, refused => {
	if (refused) return
	const code = customer.value
	if (!code) return
	for (const row of apps.value) {
		const key = activationKey(code, row.libraryId)
		if (!previews[key]?.shared) continue
		delete previews[key]
		if (previewOpen[row.libraryId]) loadPreview(row)
	}
})

/** The app was added or removed: its preview is read again (now or when next shown). */
function forgetPreview(row: LibraryAppView, code: string) {
	delete previews[activationKey(code, row.libraryId)]
	if (previewOpen[row.libraryId] && customer.value === code) loadPreview(row)
}

function focusFirst(r: HTMLButtonElement[] | HTMLButtonElement | null) {
	const el = Array.isArray(r) ? r[0] : r
	el?.focus()
}
function focusCancel() {
	focusFirst(cancelRef.value)
}
function focusRemoveCancel() {
	focusFirst(removeCancelRef.value)
}
function rowElement(libraryId: string): HTMLElement | null {
	const body = document.getElementById(`${uid}-body`)
	const rows = body ? Array.from(body.querySelectorAll<HTMLElement>("[data-library-id]")) : []
	return rows.find(el => el.dataset.libraryId === libraryId) ?? null
}
/** After a confirmation closes, the keyboard focus goes back into the row: its button, else its result line. */
function focusRow(libraryId: string, prefer: "button" | "result") {
	nextTick(() => {
		const el = rowElement(libraryId)
		if (!el) return
		const button = el.querySelector<HTMLElement>("[data-test='shuffle-library-activate'], [data-test='shuffle-library-deactivate']")
		const result = el.querySelector<HTMLElement>("[data-test='shuffle-library-row-error'], [data-test='shuffle-library-status']")
		const target = prefer === "result" ? (result ?? button) : (button ?? result)
		target?.focus()
	})
}
function cancelActivate(row: LibraryAppView) {
	confirming.value = null
	focusRow(row.libraryId, "button")
}
function askActivate(row: LibraryAppView) {
	if (isActivating(row)) return
	delete rowError[row.libraryId]
	delete rowStatus[row.libraryId]
	removing.value = null
	confirming.value = row.libraryId
	nextTick(focusCancel)
}

/** The row is in the customer's Shuffle (just added, or already there): its actions are read again. */
function markInstalled(row: LibraryAppView, appIdSent: unknown, text: string, code: string) {
	const appId = typeof appIdSent === "string" && appIdSent.trim() ? appIdSent : row.appId
	apps.value = apps.value.map(a => (a.libraryId === row.libraryId ? { ...a, installed: true, appId } : a))
	rowStatus[row.libraryId] = text
	forgetPreview(row, code)
	// the app's actions appear in this customer's catalogue
	props.catalog.reload("shuffle")
}

/** The row is no longer in the customer's Shuffle (just removed, or already gone): its actions leave the catalogue. */
function markRemoved(row: LibraryAppView, text: string, code: string) {
	apps.value = apps.value.map(a => (a.libraryId === row.libraryId ? { ...a, installed: false, appId: null } : a))
	rowStatus[row.libraryId] = text
	forgetPreview(row, code)
	props.catalog.reload("shuffle")
}

/** Whether the keyboard focus is still where the change left it (the row, or nowhere): only then is it moved. */
function focusStayed(libraryId: string): boolean {
	const active = document.activeElement
	if (!active || active === document.body) return true
	return !!rowElement(libraryId)?.contains(active)
}

async function activate(row: LibraryAppView): Promise<void> {
	const code = customer.value
	const id = row.libraryId
	confirming.value = null
	if (!code || isActivating(row)) return
	const key = activationKey(code, id)
	activating[key] = true
	delete rowError[id]
	// the button stays (reading "Activating"), so the focus waits on it
	focusRow(id, "button")
	try {
		const res = await Api.playbooks.shuffleLibraryActivate(id, code, REQUEST)
		const data = (res?.data ?? {}) as { success?: unknown; message?: unknown; app_id?: unknown }
		const msg = typeof data.message === "string" && data.message.trim() ? data.message : ""
		// another customer is shown now: its rows are its own. This customer's catalogue is read again when it is
		// picked again (the catalogue holds one customer's answer, and asks again for another).
		if (customer.value !== code) return
		if (data.success !== true) {
			rowError[id] = msg || `Shuffle didn't add ${row.name}`
			return
		}
		const text = msg || `${row.name} was added to ${code}'s Shuffle organization`
		markInstalled(row, data.app_id, text, code)
		message?.success(visibleText(text))
	} catch (err) {
		if (customer.value !== code) return
		if (httpStatus(err) === 409) {
			const c = libraryConflict(err)
			if (c.code === SHARED_ORG_CODE) {
				// SB-1: the org is shared with another customer: nothing was added, said calmly (no error)
				rowStatus[id] = c.message ?? SHARED_ORG_TEXT
				sharedFound(code)
				return
			}
			if (c.code === "already_installed") {
				// already in the customer's Shuffle: said as the server says it, and its actions reachable
				markInstalled(row, c.appId, c.message ?? `${row.name} is already in ${code}'s Shuffle organization`, code)
			} else {
				// no Shuffle for the customer, an ambiguous name...: nothing was added
				rowError[id] = c.message ?? `Shuffle didn't add ${row.name}`
			}
		} else {
			const failed = sourceErrorText(err, `Shuffle didn't add ${row.name}`)
			// SB-14D: Shuffle couldn't confirm the org's family (a 502): nothing was added, a retryable notice (no error)
			if (isOrgUnconfirmed(failed)) rowStatus[id] = failed
			else rowError[id] = failed
		}
	} finally {
		delete activating[key]
		if (customer.value === code && focusStayed(id)) focusRow(id, "result")
	}
}

// --- SH9: removing an app from the customer's Shuffle (admin) ------------------------------------------------------

function askDeactivate(row: LibraryAppView) {
	if (isDeactivating(row)) return
	delete rowError[row.libraryId]
	delete rowStatus[row.libraryId]
	confirming.value = null
	removing.value = { id: row.libraryId, inUse: null, message: null }
	nextTick(focusRemoveCancel)
}
function cancelDeactivate(row: LibraryAppView) {
	removing.value = null
	focusRow(row.libraryId, "button")
}

/** Removes the app; `force` only after the server named the saved playbooks that use it and the admin said so again. */
async function deactivate(row: LibraryAppView, force: boolean): Promise<void> {
	const code = customer.value
	const id = row.libraryId
	removing.value = null
	if (!code || isDeactivating(row)) return
	const key = activationKey(code, id)
	deactivating[key] = true
	delete rowError[id]
	focusRow(id, "button")
	let askedAgain = false
	try {
		const res = await Api.playbooks.shuffleLibraryDeactivate(id, code, { force }, REQUEST)
		const data = (res?.data ?? {}) as { success?: unknown; message?: unknown; playbooks?: unknown }
		const msg = typeof data.message === "string" && data.message.trim() ? data.message : ""
		if (customer.value !== code) return
		if (data.success !== true) {
			rowError[id] = msg || `Shuffle didn't remove ${row.name}`
			return
		}
		const text = msg || `${row.name} was removed from ${code}'s Shuffle organization`
		// a forced removal: the saved playbooks that still use the app are named
		markRemoved(row, removedText(text, data.playbooks), code)
		message?.success(visibleText(text))
		// the rows shown are read again in place (installed states, counts): none is dropped, the focus stays
		refreshInPlace()
	} catch (err) {
		if (customer.value !== code) return
		if (httpStatus(err) === 409) {
			const c = libraryConflict(err)
			if (c.code === SHARED_ORG_CODE) {
				// SB-1: the org is shared with another customer: nothing was removed, said calmly (no error)
				rowStatus[id] = c.message ?? SHARED_ORG_TEXT
				sharedFound(code)
				return
			}
			if (c.code === "in_use") {
				// saved playbooks use it: named, and removing it anyway is a second, explicit step
				removing.value = { id, inUse: c.playbooks, message: c.message }
				askedAgain = true
				nextTick(focusRemoveCancel)
				return
			}
			if (c.code === "not_installed") {
				markRemoved(row, c.message ?? `${row.name} is not in ${code}'s Shuffle organization`, code)
				return
			}
			rowError[id] = c.message ?? `Shuffle didn't remove ${row.name}`
		} else {
			const failed = sourceErrorText(err, `Shuffle didn't remove ${row.name}`)
			// SB-14D: Shuffle couldn't confirm the org's family (a 502): nothing was removed, a retryable notice (no error)
			if (isOrgUnconfirmed(failed)) rowStatus[id] = failed
			else rowError[id] = failed
		}
	} finally {
		delete deactivating[key]
		if (!askedAgain && customer.value === code && focusStayed(id)) focusRow(id, "result")
	}
}

onBeforeUnmount(() => {
	clearTimer()
	gen++
})
</script>

<style scoped lang="scss">
.rb-shl {
	display: flex;
	flex-direction: column;
	gap: 6px;
	margin-top: 6px;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 10px;
	background: var(--rb-surface);
	min-width: 0;
}
.rb-shl-toggle {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	padding: 2px 0;
	border: none;
	background: transparent;
	color: var(--rb-fg);
	font-size: 13px;
	font-weight: 700;
	text-align: left;
	cursor: pointer;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
		border-radius: 4px;
	}
}
.rb-shl-hint {
	font-size: 11.5px;
	font-weight: 500;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-shl-body {
	display: flex;
	flex-direction: column;
	gap: 8px;
	min-width: 0;
}
.rb-shl-search {
	display: flex;
	align-items: center;
	gap: 6px;
	padding: 4px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-sunken);
	color: var(--rb-fg-2);
	&:focus-within {
		border-color: var(--primary-color);
	}
}
.rb-shl-input {
	flex: 1;
	min-width: 0;
	border: none;
	outline: none;
	background: transparent;
	color: var(--rb-fg);
	font-size: 12.5px;
}
.rb-shl-results {
	display: flex;
	flex-direction: column;
	gap: 6px;
	max-height: 60vh; /* rb-cap: scrolls inside */
	overflow-y: auto;
	min-width: 0;
}
.rb-shl-row {
	display: flex;
	flex-direction: column;
	gap: 4px;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	min-width: 0;
}
.rb-shl-row-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	min-width: 0;
}
.rb-shl-name {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 13px;
	font-weight: 700;
}
.rb-shl-count {
	font-size: 11.5px;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-shl-tag {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	padding: 1px 7px;
	border: none;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	&.tag-installed {
		color: var(--rb-ink-success);
		background: color-mix(in srgb, var(--success-color) var(--rb-tint), transparent);
		cursor: pointer;
		&:hover {
			text-decoration: underline;
		}
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 1px;
		}
	}
	&.tag-missing {
		color: var(--rb-fg-2);
		background: var(--rb-sunken);
	}
}
.rb-shl-cats,
.rb-shl-desc,
.rb-shl-ask,
.rb-shl-ok,
.rb-shl-row-err,
.rb-shl-confirm-text,
.rb-shl-empty {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
	font-size: 12px;
	line-height: 1.45;
}
.rb-shl-cats {
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-shl-desc {
	color: var(--rb-fg-2);
}
.rb-shl-ask {
	color: var(--rb-fg-2);
	font-style: italic;
}
.rb-shl-ok {
	color: var(--rb-ink-success);
}
.rb-shl-row-err,
.rb-shl-error {
	color: var(--rb-ink-error);
}
.rb-shl-error {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	font-size: 12px;
	overflow-wrap: anywhere;
}
.rb-shl-empty {
	color: var(--rb-fg-2);
}
.rb-shl-confirm {
	display: flex;
	flex-direction: column;
	gap: 6px;
	padding: 8px;
	border: 1px solid var(--warning-color);
	border-radius: 8px;
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
}
.rb-shl-confirm-text {
	color: var(--rb-fg);
	font-weight: 600;
}
.rb-shl-actions {
	display: flex;
	flex-wrap: wrap;
	gap: 6px;
}
.rb-shl-btn {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 2px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	&:hover:not(:disabled):not([aria-disabled="true"]) {
		border-color: var(--primary-color);
	}
	&:disabled,
	&[aria-disabled="true"] {
		cursor: default;
		opacity: 0.7;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
	&.primary {
		color: var(--rb-ink-primary);
		border-color: var(--primary-color);
		background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
	}
	&.danger {
		color: var(--rb-ink-error);
		border-color: var(--error-color);
		background: color-mix(in srgb, var(--error-color) var(--rb-tint), transparent);
	}
}
.rb-shl-filters {
	display: flex;
	flex-wrap: wrap;
	gap: 6px 12px;
	min-width: 0;
}
.rb-shl-filter {
	display: flex;
	flex-direction: column;
	gap: 3px;
	flex: 1 1 200px;
	min-width: 0;
}
.rb-shl-filter-label {
	font-size: 11.5px;
	font-weight: 600;
	color: var(--rb-fg-2);
}
.rb-shl-limit,
.rb-shl-no-customer {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	gap: 6px;
	white-space: normal;
}
.rb-shl-no-customer-text {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-shl-note {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
.rb-shl-note {
	color: var(--rb-ink-warning);
}
.rb-shl-in-use {
	display: flex;
	flex-direction: column;
	gap: 2px;
	margin: 0;
	padding-left: 18px;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg);
}
.rb-shl-active-filters {
	overflow-wrap: anywhere;
}
.rb-shl-foot {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 10px;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-shl-more {
	align-self: flex-start;
}
.rb-shl-left-out {
	overflow-wrap: anywhere;
}
.rb-shl-loading {
	display: inline-flex;
	align-items: center;
	gap: 4px;
}
.rb-shl-spin {
	animation: rb-shl-spin 1.2s linear infinite;
}
@keyframes rb-shl-spin {
	to {
		transform: rotate(360deg);
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-shl-spin {
		animation: none;
	}
}
</style>
