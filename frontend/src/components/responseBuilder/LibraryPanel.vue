<template>
	<n-drawer v-model:show="libraryOpen" :width="libraryDrawerWidth" placement="right" content-class="rb-scope">
		<n-drawer-content title="Playbook library" closable>
			<div ref="panelRoot">
				<n-input v-model:value="librarySearch" size="small" placeholder="Search templates and playbooks" clearable class="rb-lib-search" />

				<n-tabs type="line" size="small" animated @update:value="scheduleMeasure">
					<n-tab-pane name="templates" tab="Templates">
						<!-- #1473: where the templates come from (built-in, SOCFortress's repo, customer repos); an admin manages them -->
						<div class="rb-lib-repos">
							<button type="button" class="rb-lib-repos-btn" data-test="lib-template-repos" @click="reposOpen = true">
								<Icon name="carbon:catalog" :size="13" />
								Template repos
							</button>
						</div>
						<!-- RB-31: a failed read says so with Retry, never "No starter templates."; a stale list says it couldn't refresh.
						     The failure comes first so a Retry in flight keeps its note (and its focus) until the read settles. -->
						<LibraryLoadNote v-if="libraryShown.error" :view="libraryShown" @retry="retryLibrary" />
						<div v-else-if="libraryLoading && !templates.length" class="rb-lib-empty">Loading starter templates</div>
						<div v-else-if="!templates.length && libraryShown.answered" class="rb-lib-empty">No starter templates.</div>
						<div v-else-if="templates.length && !filteredTemplates.length" class="rb-lib-empty">No template matches the search.</div>
						<LibraryLoadNote v-if="libraryShown.stale" :view="libraryShown" @retry="retryLibrary" />
						<!-- PB-1: past a dozen templates, Suggested first (the best fits, open), then one collapsible group per
						     scenario with its count, holding every template of it ("n of m" while searching, every group with a
						     match open). A header click flips its group; each region is always in the page (hidden while closed),
						     so its header's aria-controls names an element that exists. Up to a dozen: one flat list. -->
						<template v-for="g in templateView.groups" :key="g.key">
							<button
								v-if="templateView.grouped"
								type="button"
								class="rb-lib-group"
								data-test="lib-group"
								:aria-expanded="g.open"
								:aria-controls="`rb-lib-group-${g.key}`"
								@click="toggleGroup(g.key)"
							>
								<Icon :name="g.open ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
								<span class="rb-lib-group-label">{{ g.label }}</span>
								<span class="rb-lib-group-count" data-test="lib-group-count">{{ groupCount(g) }}</span>
							</button>
							<div
								:id="templateView.grouped ? `rb-lib-group-${g.key}` : undefined"
								:hidden="templateView.grouped && !g.open ? true : undefined"
								class="rb-lib-group-rows"
								data-test="lib-group-rows"
							>
								<p v-if="templateView.grouped && g.open && g.limited && !searching" class="rb-lib-group-note" data-test="lib-suggested-note">
									{{ suggestedNote(g) }}
								</p>
								<div
									v-for="t in templateView.grouped && !g.open ? [] : g.items"
									:key="t.id"
									class="rb-lib-item"
									draggable="true"
									@dragstart="onDragStart($event, t.id)"
								>
									<!-- RB-21: the row's load control (role=button) holds only the name and description; More/Less and the
									     notes are its siblings, never inside it. The body takes the mouse click, so a click anywhere on the
									     row still loads it (More/Less stops its own). -->
									<div class="rb-lib-body" @click="loadPlaybook(t.id)">
										<div
											class="rb-lib-main"
											role="button"
											tabindex="0"
											:aria-label="`Load ${visibleText(t.name)}`"
											@keydown="onRowKey($event, t.id)"
										>
											<span class="rb-lib-name">
												<span class="rb-lib-title">{{ visibleText(t.name) }}</span>
												<n-tag v-if="t.suggested" size="tiny" type="success" :bordered="false">Suggested</n-tag>
												<!-- PB-7: the alert's own detection (its name) points to this template. PB-11: also when its Shuffle
												     step can't run here (not suggested then; the note below says why) -->
												<n-tag
													v-if="t.detection_match"
													size="tiny"
													type="info"
													:bordered="false"
													data-test="lib-detection-tag"
													title="The alert's title names what this template investigates"
												>
													Matches this alert's detection
												</n-tag>
												<n-tag v-if="shuffleViews.get(t.id)" size="tiny" :bordered="false" data-test="lib-shuffle-tag">Shuffle</n-tag>
												<!-- #1473: a repo template says which repo it comes from (a built-in one says nothing) -->
												<n-tag
													v-if="t.source === 'socfortress' || t.source === 'customer'"
													size="tiny"
													:type="t.source === 'customer' ? 'warning' : 'default'"
													:bordered="false"
													data-test="lib-source-tag"
													:title="sourceTitle(t)"
												>
													{{ t.source === "customer" ? `${visibleText(t.customer_code || "")} repo` : "SOCFortress repo" }}
												</n-tag>
											</span>
											<span v-if="t.source_path" class="rb-lib-path" data-test="lib-source-path">{{ visibleText(t.source_path) }}</span>
											<span
												v-if="t.description"
												:data-pb-id="t.id"
												class="rb-lib-desc"
												:class="{ clamped: !openDescs.has(t.id), faded: !openDescs.has(t.id) && overflow.has(t.id) }"
												v-text="visibleText(t.description)"
											/>
										</div>
										<button
											v-if="t.description && (overflow.has(t.id) || openDescs.has(t.id))"
											type="button"
											class="rb-lib-more"
											@click.stop="toggleDesc(t.id)"
										>
											{{ openDescs.has(t.id) ? "Less" : "More" }}
										</button>
										<span v-if="t.tags.length" class="rb-lib-tags">
											<span v-for="tag in t.tags" :key="tag" class="rb-lib-tag">{{ visibleText(tagLabel(tag)) }}</span>
										</span>
										<template v-if="shuffleViews.get(t.id)">
											<!-- PB-11: it matches the detection, but a launch would be refused until its Shuffle step can run -->
											<span v-if="t.detection_match && !t.suggested" class="rb-lib-shuffle-missing" data-test="lib-detection-needs-shuffle">
												<Icon name="carbon:warning-alt" :size="12" />
												<span>{{ DETECTION_NEEDS_SHUFFLE }}</span>
											</span>
											<span class="rb-lib-shuffle" data-test="lib-shuffle-uses">{{ visibleText(shuffleViews.get(t.id)?.uses) }}</span>
											<span v-if="libraryChecking" class="rb-lib-shuffle" data-test="lib-shuffle-checking">{{ libraryCheckingText }}</span>
											<span v-if="shuffleViews.get(t.id)?.missing" class="rb-lib-shuffle-missing" data-test="lib-shuffle-missing">
												<Icon name="carbon:warning-alt" :size="12" />
												<span>{{ visibleText(shuffleViews.get(t.id)?.missing) }}</span>
											</span>
											<!-- SH10: an "any tool" category this customer's Shuffle has no usable tool for -->
											<span
												v-for="(m, i) in shuffleViews.get(t.id)?.missingTools ?? []"
												:key="`tool${i}`"
												class="rb-lib-shuffle-missing"
												data-test="lib-shuffle-missing-tool"
											>
												<Icon name="carbon:warning-alt" :size="12" />
												<span>{{ visibleText(m) }}</span>
											</span>
											<!-- SB-25D: an app it uses whose actions CoPilot didn't read for this customer (a launch refuses it) -->
											<span v-if="shuffleViews.get(t.id)?.unchecked" class="rb-lib-shuffle-missing" data-test="lib-shuffle-unchecked">
												<Icon name="carbon:warning-alt" :size="12" />
												<span>{{ visibleText(shuffleViews.get(t.id)?.unchecked) }}</span>
											</span>
										</template>
										<!-- RB-12D: a block type it uses (or a sub-playbook's) isn't available on this deployment: the server's fixed reason, as text -->
										<span
											v-for="row in mayNotRunRows.get(t.id) ?? []"
											:key="`mnr-${row.type}`"
											class="rb-lib-shuffle-missing"
											data-test="lib-may-not-run"
										>
											<Icon name="carbon:warning-alt" :size="12" />
											<span><strong>{{ MAY_NOT_RUN_WORD }}</strong> · {{ visibleText(row.label) }}: {{ visibleText(row.reason) }}</span>
										</span>
										<span class="rb-lib-meta">
											<span>{{ t.node_count }} block{{ t.node_count === 1 ? "" : "s" }}</span>
											<span v-if="t.created_by">· {{ visibleText(t.created_by) }}</span>
											<span v-if="updatedText(t.updated_at)">· {{ updatedText(t.updated_at) }}</span>
										</span>
									</div>
									<!-- SB-8D: an app it uses has no saved credential in this customer's Shuffle. A sibling of the row's
									     "Load" button (never inside it, where a screen reader would flatten it), re-checked without
									     loading the row; kept after a re-check so its answer stays said. -->
									<div
										v-if="shuffleViews.get(t.id)?.unready || keptRecheck.has(t.id)"
										class="rb-lib-recheck"
										@click.capture="keepRecheck(t.id)"
									>
										<span v-if="shuffleViews.get(t.id)?.unready" class="rb-lib-shuffle-missing" data-test="lib-shuffle-unready">
											<Icon name="carbon:warning-alt" :size="12" />
											<span>{{ visibleText(shuffleViews.get(t.id)?.unready) }}</span>
										</span>
										<ShuffleCredentialRecheck v-if="recheckHere" needed />
									</div>
								</div>
							</div>
						</template>
						<!-- SB-27D: Shuffle's use-cases offered as templates (one customer picked; read once opened) -->
						<ShuffleUsecases :live="liveCategories" :search="librarySearch" />
					</n-tab-pane>

					<n-tab-pane name="saved" tab="Saved">
						<!-- RB-31: as on Templates: "No saved playbooks yet." only for a successful empty answer -->
						<LibraryLoadNote v-if="libraryShown.error" :view="libraryShown" @retry="retryLibrary" />
						<div v-else-if="libraryLoading && !savedPlaybooks.length" class="rb-lib-empty">Loading saved playbooks</div>
						<div v-else-if="!savedPlaybooks.length && libraryShown.answered" class="rb-lib-empty">No saved playbooks yet.</div>
						<div v-else-if="savedPlaybooks.length && !filteredSavedPlaybooks.length" class="rb-lib-empty">No saved playbook matches the search.</div>
						<LibraryLoadNote v-if="libraryShown.stale" :view="libraryShown" @retry="retryLibrary" />
						<div
							v-for="p in filteredSavedPlaybooks"
							:key="p.id"
							class="rb-lib-item"
							draggable="true"
							@dragstart="onDragStart($event, p.id)"
						>
							<!-- RB-21: the row's load control (role=button) holds only the name and description; More/Less and the
							     notes are its siblings, never inside it. The body takes the mouse click, so a click anywhere on the
							     row still loads it (More/Less stops its own). -->
							<div class="rb-lib-body" @click="loadPlaybook(p.id)">
								<div
									class="rb-lib-main"
									role="button"
									tabindex="0"
									:aria-label="`Load ${visibleText(p.name)}`"
									@keydown="onRowKey($event, p.id)"
								>
									<span class="rb-lib-name">
										<span class="rb-lib-title">{{ visibleText(p.name) }}</span>
										<n-tag v-if="p.suggested" size="tiny" type="success" :bordered="false">Suggested</n-tag>
										<n-tag v-if="p.customer_code" size="tiny" type="info" :bordered="false">{{ visibleText(p.customer_code) }}</n-tag>
										<n-tag v-if="shuffleViews.get(p.id)" size="tiny" :bordered="false" data-test="lib-shuffle-tag">Shuffle</n-tag>
									</span>
									<span
										v-if="p.description"
										:data-pb-id="p.id"
										class="rb-lib-desc"
										:class="{ clamped: !openDescs.has(p.id), faded: !openDescs.has(p.id) && overflow.has(p.id) }"
										v-text="visibleText(p.description)"
									/>
								</div>
								<button
									v-if="p.description && (overflow.has(p.id) || openDescs.has(p.id))"
									type="button"
									class="rb-lib-more"
									@click.stop="toggleDesc(p.id)"
								>
									{{ openDescs.has(p.id) ? "Less" : "More" }}
								</button>
								<span v-if="p.tags.length" class="rb-lib-tags">
									<span v-for="tag in p.tags" :key="tag" class="rb-lib-tag">{{ visibleText(tagLabel(tag)) }}</span>
								</span>
								<template v-if="shuffleViews.get(p.id)">
									<span class="rb-lib-shuffle" data-test="lib-shuffle-uses">{{ visibleText(shuffleViews.get(p.id)?.uses) }}</span>
									<span v-if="libraryChecking" class="rb-lib-shuffle" data-test="lib-shuffle-checking">{{ libraryCheckingText }}</span>
									<span v-if="shuffleViews.get(p.id)?.missing" class="rb-lib-shuffle-missing" data-test="lib-shuffle-missing">
										<Icon name="carbon:warning-alt" :size="12" />
										<span>{{ visibleText(shuffleViews.get(p.id)?.missing) }}</span>
									</span>
									<!-- SH10: an "any tool" category this customer's Shuffle has no usable tool for -->
									<span
										v-for="(m, i) in shuffleViews.get(p.id)?.missingTools ?? []"
										:key="`tool${i}`"
										class="rb-lib-shuffle-missing"
										data-test="lib-shuffle-missing-tool"
									>
										<Icon name="carbon:warning-alt" :size="12" />
										<span>{{ visibleText(m) }}</span>
									</span>
									<!-- SB-25D: an app it uses whose actions CoPilot didn't read for this customer (a launch refuses it) -->
									<span v-if="shuffleViews.get(p.id)?.unchecked" class="rb-lib-shuffle-missing" data-test="lib-shuffle-unchecked">
										<Icon name="carbon:warning-alt" :size="12" />
										<span>{{ visibleText(shuffleViews.get(p.id)?.unchecked) }}</span>
									</span>
								</template>
								<!-- RB-12D: a block type it uses (or a sub-playbook's) isn't available on this deployment: the server's fixed reason, as text -->
								<span
									v-for="row in mayNotRunRows.get(p.id) ?? []"
									:key="`mnr-${row.type}`"
									class="rb-lib-shuffle-missing"
									data-test="lib-may-not-run"
								>
									<Icon name="carbon:warning-alt" :size="12" />
									<span><strong>{{ MAY_NOT_RUN_WORD }}</strong> · {{ visibleText(row.label) }}: {{ visibleText(row.reason) }}</span>
								</span>
								<span class="rb-lib-meta">
									<span>{{ p.node_count }} block{{ p.node_count === 1 ? "" : "s" }}</span>
									<span v-if="p.created_by">· {{ visibleText(p.created_by) }}</span>
									<span v-if="updatedText(p.updated_at)">· {{ updatedText(p.updated_at) }}</span>
									<span v-if="(p.used_by ?? 0) > 0" class="rb-lib-used">· Used by {{ p.used_by }} playbook{{ p.used_by === 1 ? "" : "s" }}</span>
								</span>
							</div>
							<button
								class="rb-lib-del"
								data-testid="rb-lib-delete"
								:disabled="!canDeletePlaybook(p)"
								:title="deleteTitle(p)"
								:aria-label="`Delete ${visibleText(p.name)}`"
								@click.stop="canDeletePlaybook(p) && deletePlaybook(p)"
							>
								<Icon name="carbon:trash-can" :size="14" />
							</button>
							<!-- SB-8D: as on a template row: beside the row's buttons, never inside its "Load" button -->
							<div
								v-if="shuffleViews.get(p.id)?.unready || keptRecheck.has(p.id)"
								class="rb-lib-recheck"
								@click.capture="keepRecheck(p.id)"
							>
								<span v-if="shuffleViews.get(p.id)?.unready" class="rb-lib-shuffle-missing" data-test="lib-shuffle-unready">
									<Icon name="carbon:warning-alt" :size="12" />
									<span>{{ visibleText(shuffleViews.get(p.id)?.unready) }}</span>
								</span>
								<ShuffleCredentialRecheck v-if="recheckHere" needed />
							</div>
						</div>
					</n-tab-pane>

					<n-tab-pane name="runs" tab="Recent runs">
						<!-- RB-18D: a failed read says so (Retry), never "No runs yet."; older runs load on request -->
						<div v-if="historyShown.loadingFirst" class="rb-lib-empty" data-test="history-loading">{{ HISTORY_LOADING }}</div>
						<div v-else-if="historyShown.empty" class="rb-lib-empty">{{ HISTORY_EMPTY }}</div>
						<!-- DE-9: a past run leads with its playbook's name, then its status as an icon and a word (the shared
						     run-status vocabulary, never a colour alone), its facts, when, and the run id in full -->
						<div v-for="row in recentRows" :key="row.runId" class="rb-lib-item">
							<button type="button" class="rb-lib-main" @click="openRun(row.runId)">
								<span class="rb-run-head">
									<span class="rb-run-pb" data-test="rb-run-name">{{ visibleText(row.name) }}</span>
									<StatusChip :view="row.view" class="rb-run-status" data-test="rb-run-status" />
									<span
										v-if="row.simulated"
										class="rb-run-sim"
										title="Launched in simulation mode. Open the run to see what each change action did."
									>
										Simulated
									</span>
									<span v-if="row.needsResume" class="rb-run-resume" title="Interrupted: open it to resume or settle its blocks">
										Needs resume
									</span>
								</span>
								<span class="rb-lib-meta" data-test="rb-run-meta">{{ row.metaText }}</span>
								<span class="rb-run-id" data-test="rb-run-id"><Breakable :text="row.runId" mono /></span>
								<time v-if="row.time" class="rb-run-time" :datetime="row.time.utc" :title="`UTC ${row.time.utc}`">
									{{ row.timeText }}
								</time>
							</button>
							<button class="rb-lib-del" title="Copy run id" aria-label="Copy run id" @click.stop="copyRunId(row.runId)">
								<Icon name="carbon:copy" :size="14" />
							</button>
						</div>
						<RunHistoryMore :state="historyState" :count="history.length" @retry="loadHistory?.()" @older="loadOlderHistory?.()" />
					</n-tab-pane>
				</n-tabs>
			</div>
			<TemplateReposModal v-if="reposOpen" v-model:show="reposOpen" :is-admin="!!isAdmin" @changed="cat.reload('library')" />
		</n-drawer-content>
	</n-drawer>
</template>

<script setup lang="ts">
// The saved-playbook library (D18): a right drawer with three tabs — Templates, Saved and Recent runs.
// Extracted out of ResponseBuilder.vue so names and descriptions show in full (3 lines + More, never a
// collapse that draws its own ellipsis), run ids show in full with Copy, and each row can be dragged onto
// the canvas as a sub-playbook block. All state comes from the builder context. Every string from the API is
// a text node (visibleText / Breakable), never markup.
import type { LibraryShuffleView } from "./shuffle"
import type { TemplateGroup } from "./templateGroups"
import type { ShuffleCategory } from "@/types/playbooks.d"
import { useWindowSize } from "@vueuse/core"
import { NDrawer, NDrawerContent, NInput, NTabPane, NTabs, NTag, useMessage } from "naive-ui"
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { recentRunRow } from "./blockView"
import Breakable from "./Breakable.vue"
import { ENTRY_MIME } from "./catalog"
import { writeClipboard } from "./clipboard"
import { libraryLoadView } from "./libraryLoad"
import LibraryLoadNote from "./LibraryLoadNote.vue"
import { libraryMayNotRun, MAY_NOT_RUN_WORD } from "./mayNotRun"
import { HISTORY_EMPTY, HISTORY_LOADING, historyView } from "./runHistory"
import RunHistoryMore from "./RunHistoryMore.vue"
import { libraryShuffleView } from "./shuffle"
import ShuffleCredentialRecheck from "./ShuffleCredentialRecheck.vue"
import { DETECTION_NEEDS_SHUFFLE } from "./shuffleLibrary"
import ShuffleUsecases from "./ShuffleUsecases.vue"
import StatusChip from "./StatusChip.vue"
import { groupTemplates, tagLabel } from "./templateGroups"
import TemplateReposModal from "./TemplateReposModal.vue"
import { visibleText } from "./untrustedText"
import { drawerWidth } from "./workspace"

const {
	libraryOpen,
	librarySearch,
	templates,
	savedPlaybooks,
	filteredTemplates,
	filteredSavedPlaybooks,
	libraryLoading,
	history,
	// RB-18D: older test contexts may lack these three, so they are read optionally
	historyState,
	loadHistory,
	loadOlderHistory,
	loadPlaybook,
	deletePlaybook,
	canDeletePlaybook,
	openRun,
	runAge,
	cat,
	alertSummary,
	isAdmin
} = useBuilderContext()

// #1473: the template repos window, and a repo template's origin for its tag's title
const reposOpen = ref(false)
function sourceTitle(t: { source?: string | null; source_repo?: string | null; source_path?: string | null }): string {
	const where = [t.source_repo, t.source_path].filter(Boolean).join(" / ")
	return `From the template repo ${where}`
}

/**
 * PB-1: the Templates tab grouped by scenario (templateGroups.ts): Suggested first and open, the scenarios closed until
 * opened, every group with a match open while searching. A header click flips its group from that start: browsing and
 * the search in progress keep separate sets of flips (a new Set each time, so the change is seen), so a click while
 * searching shows at once and never changes the groups the analyst left open or closed; a new search starts afresh.
 */
const browseFlips = ref<Set<string>>(new Set())
const searchFlips = ref<Set<string>>(new Set())
const searching = computed(() => librarySearch.value.trim().length > 0)
watch(librarySearch, () => {
	if (searchFlips.value.size) searchFlips.value = new Set()
})
function toggleGroup(key: string) {
	const flips = searching.value ? searchFlips : browseFlips
	const next = new Set(flips.value)
	if (next.has(key)) next.delete(key)
	else next.add(key)
	flips.value = next
}
const groupFlips = computed(() => (searching.value ? searchFlips.value : browseFlips.value))
const templateView = computed(() => groupTemplates(templates.value, filteredTemplates.value, librarySearch.value, groupFlips.value))
function groupCount(g: TemplateGroup): string {
	return searching.value || g.limited ? `${g.items.length} of ${g.total}` : String(g.items.length)
}
function suggestedNote(g: TemplateGroup): string {
	return `The ${g.items.length} best fits for this alert. All ${g.total} that fit are marked Suggested in their scenario groups.`
}

/**
 * SH10: this customer's "any tool" categories as the Shuffle catalogue already read lists them (never another
 * customer's, never a load of its own): the library row's fallback when the server says nothing about them.
 */
const liveCategories = computed<ShuffleCategory[] | null>(() => {
	const state = cat?.sources?.value?.shuffle
	const data = state?.data
	const customer = cat?.shuffleCustomer?.value ?? null
	if (!state || !data || !customer || data.customer !== customer || state.customer !== customer) return null
	if (data.status?.available !== true || data.catalogue?.categories_unavailable === true) return null
	const list = data.catalogue?.categories
	return Array.isArray(list) ? list : null
})

/**
 * SBD-7: whether the library in hand was listed for what the builder asks for now (the alert, else its customer). A
 * mock or an older catalogue without the flag counts as current, as before.
 */
const libraryCurrent = computed(() => cat?.libraryCurrent?.value ?? true)

/**
 * RB-31: what the library read left (a failure with nothing held, a stale list, a successful answer); a mock or an
 * older catalogue without it reads as answered, as before.
 */
const libraryShown = computed(() => libraryLoadView(cat?.libraryLoad?.value))
function retryLibrary() {
	void cat?.reload?.("library")
}

/**
 * SBD-7: while the listing is another customer's (a reload pending or failed after a customer change), its
 * per-customer claims are left out: the row says only what it uses, plus this line.
 */
const libraryChecking = computed(() => !libraryCurrent.value && !!(cat?.shuffleCustomer?.value ?? null))
// RB-31: when the re-read for this customer failed, the note above the rows carries a Retry: the rows point at it
const libraryCheckingText = computed(() => {
	if (libraryLoading.value) return "Checking this customer's Shuffle"
	if (libraryShown.value.stale) return "This customer's Shuffle hasn't been checked: use Retry above"
	return "This customer's Shuffle hasn't been checked: reopen the library to try again"
})

/**
 * RB-12D: per template and saved row, the block types the server says aren't available on this deployment (its
 * `unavailable_types`), each with its label and reason from /node-types. Only a computed, non-empty list says anything:
 * null or absent is unknown (never "all available") and an empty list is all available, so neither shows a line.
 */
const mayNotRunRows = computed(() => {
	const out = new Map<string, { type: string; label: string; reason: string }[]>()
	const types = cat?.nodeTypes?.value ?? []
	for (const p of [...filteredTemplates.value, ...filteredSavedPlaybooks.value]) {
		const v = libraryMayNotRun(p, types)
		if (v.state === "some") out.set(p.id, v.rows)
	}
	return out
})

// SH6: the Shuffle apps a template (or saved playbook) uses, and the ones this customer's Shuffle lacks (SH5), per row
const shuffleViews = computed(() => {
	const out = new Map<string, LibraryShuffleView>()
	const current = libraryCurrent.value
	for (const p of [...filteredTemplates.value, ...filteredSavedPlaybooks.value]) {
		// SBD-7: another customer's claims never show under this one (the live categories, this customer's, still may)
		const row = current
			? p
			: {
					...p,
					shuffle_missing_apps: undefined,
					shuffle_available: undefined,
					shuffle_missing_categories: undefined,
					shuffle_unready_apps: undefined,
					shuffle_unchecked_apps: undefined
				}
		const v = libraryShuffleView(row, liveCategories.value)
		if (v) out.set(p.id, v)
	}
	return out
})

/**
 * SB-8D: the server says which apps lack a credential for the customer the library was listed for: the alert's when it
 * was listed for an alert, else (SBD-7) the customer it was listed for. The re-check asks the catalogue's Shuffle
 * customer, so a row offers it only when the two are the same customer (and the listing is current), so a re-check
 * never reads one customer's Shuffle while the row's line speaks of another's.
 */
const recheckHere = computed(() => {
	if (!libraryCurrent.value) return false
	const listed = cat?.shuffleCustomer?.value ?? null
	const listedFor = cat?.libraryListedFor?.value
	const libraryCustomer = typeof listedFor === "string" ? listedFor : (alertSummary?.value?.customer_code ?? null)
	return !!listed && listed === libraryCustomer
})
/** Rows whose re-check was used: the control stays there (with its answer) after the "unready" line clears. */
const keptRecheck = ref<Set<string>>(new Set())
function keepRecheck(id: string) {
	if (keptRecheck.value.has(id)) return
	keptRecheck.value = new Set([...keptRecheck.value, id])
}

// D36: only a playbook's creator or an admin may delete it (the server's rule): anyone else sees the button disabled,
// with who can.
function deleteTitle(p: { created_by?: string | null }): string {
	if (canDeletePlaybook(p)) return "Delete"
	return `Only ${p.created_by ? visibleText(p.created_by) : "its creator"} or an admin can delete this playbook`
}

const message = useMessage()
// RB-41: min(720px, 92% of the window), following the window as it is resized (as PlaybookSettings' drawer does): the
// panel stays mounted, so a width read once at setup kept a wide window's 720px on a window narrowed since
const { width: viewportWidth } = useWindowSize()
const libraryDrawerWidth = computed(() => drawerWidth(viewportWidth.value, 720))

// The row's load control is a role="button" div (not a <button>) holding only the name and description; RB-21: the
// More/Less toggle, the notes and the row's Delete are its siblings, so no button sits inside a button (invalid,
// inaccessible markup). A plain wrapper (.rb-lib-body) takes the mouse click, so clicking anywhere on the row still
// loads it, and More/Less stops its own click. Enter/Space on the row loads it, but only when the row itself holds
// focus (a key press from inside it is ignored).
function onRowKey(e: KeyboardEvent, id: string) {
	if (e.target !== e.currentTarget) return
	if (e.key === "Enter" || e.key === " ") {
		e.preventDefault()
		loadPlaybook(id)
	}
}

// Dragging a library row onto the canvas adds it as a sub-playbook block, through the same ENTRY_MIME drop
// path the Apps & Actions browser uses (the catalogue keys every playbook as `playbooks:<id>`).
function onDragStart(e: DragEvent, id: string) {
	if (!e.dataTransfer) return
	e.dataTransfer.setData(ENTRY_MIME, `playbooks:${id}`)
	e.dataTransfer.effectAllowed = "copy"
}

// Per-row description show-more: a height cap when collapsed, faded only when the text really overflows (a
// description that fits its three lines exactly is never faded), and a visible toggle then (the same technique as the
// Apps browser's CatalogRow — never a CSS line clamp). The descriptions are found from one container ref (no per-row
// ref callbacks), so a render never re-registers anything. The drawer renders its content only once opened, its tabs
// mount their panes lazily, and the rows arrive after the list loads: a ResizeObserver on the container and on every
// description measures again whenever any of them settles or changes size, and a change of the listed rows observes
// the new ones. Its callbacks are coalesced to one measure per frame, and `overflow` is written only when it changed,
// so showing More (which resizes the container) settles instead of looping.
const panelRoot = ref<HTMLElement | null>(null)
const overflow = ref<Set<string>>(new Set())
const openDescs = ref<Set<string>>(new Set())
let ro: ResizeObserver | null = null
let frame = 0
function measure() {
	const root = panelRoot.value
	if (!root) return
	const next = new Set<string>()
	root.querySelectorAll<HTMLElement>("[data-pb-id]").forEach(el => {
		const id = el.dataset.pbId
		if (id && el.scrollHeight > el.clientHeight + 1) next.add(id)
	})
	const changed = next.size !== overflow.value.size || [...next].some(id => !overflow.value.has(id))
	if (changed) overflow.value = next
}
function scheduleFrame() {
	if (typeof requestAnimationFrame !== "function") {
		measure()
		return
	}
	if (frame) return
	frame = requestAnimationFrame(() => {
		frame = 0
		measure()
	})
}
/** Observes the container and every description now in it (a browser without ResizeObserver keeps the resize path). */
function observeDescs() {
	ro?.disconnect()
	const root = panelRoot.value
	if (typeof ResizeObserver === "undefined" || !root) return
	ro ??= new ResizeObserver(() => scheduleFrame())
	ro.observe(root)
	root.querySelectorAll<HTMLElement>("[data-pb-id]").forEach(el => ro?.observe(el))
}
function refresh() {
	nextTick(() => {
		observeDescs()
		measure()
	})
}
function scheduleMeasure() {
	refresh()
}
function toggleDesc(id: string) {
	const next = new Set(openDescs.value)
	if (next.has(id)) next.delete(id)
	else next.add(id)
	openDescs.value = next
	nextTick(measure)
}
// the drawer opening (its content mounts), the list loading, or the listed rows changing: observe and measure again
watch([panelRoot, filteredTemplates, filteredSavedPlaybooks, libraryLoading, libraryOpen, groupFlips], refresh, { flush: "post" })
onMounted(() => {
	refresh()
	window.addEventListener("resize", measure)
})
onBeforeUnmount(() => {
	ro?.disconnect()
	ro = null
	if (frame && typeof cancelAnimationFrame === "function") cancelAnimationFrame(frame)
	frame = 0
	window.removeEventListener("resize", measure)
})

function updatedText(iso?: string | null): string {
	return runAge(iso)
}
// DE-9: Recent runs rows (recentRunRow): the name, the status view, the facts as one line (untrusted names through
// visibleText), and when: local time without milliseconds with its age beside it, the UTC ISO time in the title
// RB-18D: the loading, empty and error states around the rows (an older context without historyState reads as before)
const historyShown = computed(() => historyView(historyState, history.value.length))
const recentRows = computed(() =>
	history.value.map(r => {
		const row = recentRunRow(r)
		const age = runAge(r.created_at)
		return {
			...row,
			simulated: r.simulated === true,
			needsResume: r.needs_resume === true,
			metaText: row.meta.map(m => visibleText(m)).join(" · "),
			timeText: row.time ? (age ? `${row.time.local} · ${age}` : row.time.local) : ""
		}
	})
)
async function copyRunId(id: string) {
	const ok = await writeClipboard(id)
	if (ok) message.success("Run id copied")
	else message.error("Couldn't copy the run id")
}
</script>

<style scoped lang="scss">
.rb-lib-search { margin-bottom: 10px; }
/* PB-1: a scenario group's header (a full-width button: chevron, the group's name, its count), rows below it */
.rb-lib-group {
	display: flex; flex-wrap: wrap; align-items: center; gap: 6px; width: 100%; margin: 6px 0; padding: 6px 8px;
	border: 1px solid var(--rb-line); border-radius: 8px; background: var(--rb-sunken); color: var(--rb-fg);
	font-size: 12.5px; font-weight: 600; text-align: left; cursor: pointer;
	&:hover { border-color: var(--primary-color); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
}
.rb-lib-group-label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.rb-lib-group-count {
	flex-shrink: 0; padding: 0 7px; border-radius: 999px; font-size: 11px; font-weight: 600;
	color: var(--rb-fg-2); background: var(--rb-surface); font-variant-numeric: tabular-nums;
}
.rb-lib-group-rows { width: 100%; }
.rb-lib-group-note { margin: 0 0 6px; font-size: 12px; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-lib-empty { font-size: 12px; color: var(--rb-fg-2); padding: 10px 2px; }

.rb-lib-item {
	display: flex; flex-wrap: wrap; align-items: flex-start; gap: 8px; width: 100%; padding: 9px 10px; margin-bottom: 6px;
	border: 1px solid var(--rb-line); border-radius: 8px; background: var(--rb-surface); color: var(--rb-fg);
	transition: border-color 0.15s;
	&:hover { border-color: var(--primary-color); }
}
/* RB-21: the row's content: its load control, More/Less and the notes as siblings; a click anywhere loads */
.rb-lib-body {
	display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: 0; cursor: pointer; text-align: left;
	.rb-lib-main { flex: none; }
}
.rb-lib-main {
	display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: 0;
	border: none; background: transparent; color: inherit; cursor: pointer; text-align: left; padding: 0;
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 6px; }
}
.rb-lib-name {
	display: flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0; overflow-wrap: anywhere;
	font-size: 13px; font-weight: 600;
}
.rb-lib-title { min-width: 0; overflow-wrap: anywhere; }
.rb-lib-desc {
	min-width: 0; overflow-wrap: anywhere; white-space: pre-wrap; font-size: 12px; line-height: 1.4; color: var(--rb-fg-2);
	/* collapsed behind "More": a height cap (faded when it hides something), never a clamp that draws its own ellipsis */
	&.clamped {
		max-height: calc(3 * 1.4em); /* rb-clamp: show-more */
		overflow: hidden; /* rb-clamp: show-more */
	}
	/* faded only when something is hidden: a description that fits its three lines exactly stays fully readable */
	&.clamped.faded {
		mask-image: linear-gradient(to bottom, #000 70%, transparent);
	}
}
.rb-lib-more {
	align-self: flex-start; padding: 0; border: none; background: transparent; color: var(--rb-ink-primary);
	font-size: 11.5px; font-weight: 600; cursor: pointer;
	&:hover { text-decoration: underline; }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
}
.rb-lib-tags { display: flex; flex-wrap: wrap; gap: 4px; }
/* #1473: the template repos button, and a repo template's folder */
.rb-lib-repos { display: flex; justify-content: flex-end; margin: 2px 0 6px; }
.rb-lib-repos-btn {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 2px 6px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: transparent;
	color: var(--rb-fg-2);
	font-size: 11.5px;
	cursor: pointer;
	&:hover { color: var(--primary-color); border-color: var(--primary-color); }
}
.rb-lib-path { display: block; margin-top: 2px; font-family: var(--rb-mono); font-size: 11px; color: var(--rb-fg-3); overflow-wrap: anywhere; }
.rb-lib-tag {
	font-size: 11px; font-weight: 600; padding: 1px 7px; border-radius: 999px;
	color: var(--rb-fg-2); background: var(--rb-sunken);
}
.rb-lib-shuffle { min-width: 0; overflow-wrap: anywhere; font-size: 11.5px; line-height: 1.4; color: var(--rb-fg-2); }
.rb-lib-shuffle-missing {
	display: flex; align-items: flex-start; gap: 4px; min-width: 0; overflow-wrap: anywhere;
	font-size: 11.5px; line-height: 1.4; color: var(--rb-ink-warning);
}
/* SB-8D: the "unready" line and its re-check, on a line of their own below the row's buttons */
.rb-lib-recheck { display: flex; flex-direction: column; gap: 2px; flex-basis: 100%; min-width: 0; }
.rb-lib-meta {
	display: flex; flex-wrap: wrap; gap: 5px; min-width: 0; overflow-wrap: anywhere;
	font-size: 11px; color: var(--rb-fg-2); font-variant-numeric: tabular-nums;
}
.rb-run-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
.rb-run-id { min-width: 0; overflow-wrap: anywhere; font-size: 11px; color: var(--rb-fg-2); }
.rb-run-sim {
	flex-shrink: 0; padding: 0 6px; border-radius: 999px; font-size: 11px; font-weight: 600;
	color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent);
}
.rb-run-resume {
	flex-shrink: 0; padding: 0 6px; border-radius: 999px; font-size: 11px; font-weight: 600;
	color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	border: 1px solid color-mix(in srgb, var(--warning-color) 40%, transparent);
}
.rb-run-pb { min-width: 0; overflow-wrap: anywhere; font-size: 12.5px; font-weight: 600; color: var(--rb-fg); }
.rb-run-time { font-size: 11px; color: var(--rb-fg-2); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.rb-lib-del {
	border: none; background: transparent; color: var(--rb-fg-2); cursor: pointer; padding: 3px; flex-shrink: 0;
	display: inline-flex; border-radius: 6px;
	&:hover:not(:disabled) { background: var(--rb-hover); color: var(--primary-color); }
	&[data-testid="rb-lib-delete"]:hover:not(:disabled) { color: var(--rb-ink-error); }
	&:disabled { opacity: 0.4; cursor: not-allowed; }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
}
</style>
