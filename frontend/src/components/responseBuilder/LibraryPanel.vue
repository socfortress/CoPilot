<template>
	<section v-if="libraryOpen" ref="pageRoot" class="rb-lib-page rb-scope" aria-label="Playbook library" data-testid="rb-library" @keydown="onPageKey">
		<!-- what the library is being read for: the alert a playbook will run on (its suggested templates come first) -->
		<LibraryAlertStrip v-if="alertSummary" :alert="alertSummary" @changed="retryLibrary" />
		<div class="rb-lib-cols">
			<!-- where a playbook comes from: one entry per place, each with its count -->
			<nav class="rbc-pane rb-lib-nav" aria-label="Library sections">
				<template v-for="e in navItems" :key="e.key">
					<div v-if="e.heading" class="rb-lib-nav-group">
						<div class="rbc-lb rb-lib-nav-label" data-test="lib-nav-templates">Templates · {{ templates.length }}</div>
						<!-- RB-31: "No starter templates." only for a successful empty answer (a failed read is said in the list) -->
						<div v-if="!libraryShown.error && libraryLoading && !templates.length" class="rb-lib-empty rb-lib-nav-note">Loading starter templates</div>
						<div v-else-if="!libraryShown.error && !templates.length && libraryShown.answered" class="rb-lib-empty rb-lib-nav-note">No starter templates.</div>
					</div>
					<button
						v-else
						type="button"
						class="rbc-navi"
						data-test="lib-nav"
						:data-key="e.key"
						:aria-current="view === e.key ? 'true' : undefined"
						@click="pick(e.key)"
					>
						<Icon :name="e.icon" :size="15" />
						<span class="rbc-x rb-lib-nav-name">{{ e.label }}</span>
						<span v-if="e.count" class="rbc-t11 rbc-mono rb-lib-nav-count" data-test="lib-nav-count">{{ e.count }}</span>
					</button>
				</template>
			</nav>

			<div ref="panelRoot" class="rb-lib-main-col">
				<div class="rb-lib-title-row">
					<h2 class="rb-lib-heading" data-test="lib-title">{{ title }}</h2>
					<label class="rbc-inp rb-lib-search">
						<Icon name="carbon:search" :size="14" />
						<input
							v-model="librarySearch"
							type="text"
							role="searchbox"
							autocomplete="off"
							placeholder="Search templates and playbooks"
							aria-label="Search templates and playbooks"
							data-test="lib-search"
						/>
						<button v-if="librarySearch" type="button" class="rb-lib-search-clear" aria-label="Clear the search" @click="clearSearch">
							<Icon name="carbon:close" :size="14" />
						</button>
					</label>
				</div>

				<div class="rb-lib-list">
					<template v-if="listsPlaybooks">
						<!-- RB-31: a failed read says so with Retry, never an empty line; a stale list says it couldn't refresh.
						     A Retry in flight keeps its note (and its focus) until the read settles. -->
						<LibraryLoadNote v-if="libraryShown.error || libraryShown.stale" class="rb-lib-note" :view="libraryShown" @retry="retryLibrary" />
						<!-- a search lists every match; an entry picked meanwhile narrows it to that entry -->
						<p v-if="searching && view !== VIEW_SEARCH" class="rb-lib-scope" data-test="lib-search-scope">
							Matches in this section only.
							<button type="button" class="rbc-link" data-test="lib-search-all" @click="showAllMatches">Show every match</button>
						</p>
						<template v-if="!libraryShown.error">
							<template v-if="view === ENTRY_ALERT && !sections.length">
								<div v-if="libraryLoading" class="rb-lib-empty">Loading the playbooks that fit this alert</div>
								<div v-else-if="searching" class="rb-lib-empty">Nothing that fits this alert matches the search.</div>
								<div v-else class="rb-lib-empty">No starter template or saved playbook fits this alert. Pick a section on the left to browse them all.</div>
							</template>
							<template v-if="view === VIEW_SEARCH">
								<div v-if="templates.length && !filteredTemplates.length" class="rb-lib-empty">No template matches the search.</div>
								<div v-if="savedPlaybooks.length && !filteredSavedPlaybooks.length" class="rb-lib-empty">No saved playbook matches the search.</div>
							</template>
						</template>
					</template>

					<template v-for="s in sections" :key="s.key">
						<h3 class="rbc-th rb-lib-th" data-test="lib-section" :data-key="s.key">
							<span class="rbc-x">{{ s.label }} · {{ s.count }}</span>
						</h3>
						<p v-if="s.note" class="rb-lib-group-note" data-test="lib-suggested-note">{{ s.note }}</p>
						<template v-if="!libraryShown.error && !s.items.length">
							<div v-if="s.saved && libraryLoading && !savedPlaybooks.length" class="rb-lib-empty">Loading saved playbooks</div>
							<div v-else-if="s.saved && !savedPlaybooks.length && libraryShown.answered" class="rb-lib-empty">No saved playbooks yet.</div>
							<div v-else-if="s.saved && savedPlaybooks.length" class="rb-lib-empty">No saved playbook matches the search.</div>
							<div v-else-if="!s.saved" class="rb-lib-empty">No template matches the search.</div>
						</template>
						<div v-for="p in s.items" :key="p.id" class="rb-lib-item" :class="{ on: previewId === p.id }">
							<span class="rbc-tile rbc-tile--lg rb-lib-tile" :class="`rbc-cat-${tileOf(p, s).category}`" @click="loadPlaybook(p.id)">
								<Icon :name="tileOf(p, s).icon" :size="17" />
							</span>
							<!-- RB-21: the row's load control (role=button) holds only the name and description; More/Less, the
							     note and the facts are its siblings, never inside it. The body takes the mouse click, so a click anywhere on the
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
										<span v-if="shuffleViews.get(p.id)" class="rbc-tag" data-test="lib-shuffle-tag">Shuffle</span>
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
									class="rbc-link rb-lib-more"
									@click.stop="toggleDesc(p.id)"
								>
									{{ openDescs.has(p.id) ? "Less" : "More" }}
								</button>
								<!-- PB-11: it matches the detection, but a launch would be refused until its Shuffle step can run -->
								<span
									v-if="!s.saved && p.detection_match && !p.suggested && shuffleViews.get(p.id)"
									class="rb-lib-shuffle-missing"
									data-test="lib-detection-needs-shuffle"
								>
									<Icon name="carbon:warning-alt" :size="12" />
									<span>{{ DETECTION_NEEDS_SHUFFLE }}</span>
								</span>
								<!-- a saved playbook's facts: who saved it, for whom, when, and what uses it (a template's are in the preview) -->
								<span v-if="s.saved" class="rb-lib-meta">
									<span v-if="p.created_by">Saved by {{ visibleText(p.created_by) }} ·</span>
									<span>{{ customerText(p) }}</span>
									<span v-if="updatedText(p.updated_at)">· {{ updatedText(p.updated_at) }}</span>
									<span v-if="(p.used_by ?? 0) > 0" class="rb-lib-used">· {{ usedByText(p) }}</span>
								</span>
							</div>
							<!-- how it fits the alert, then: Preview (the flow, beside the list), Run (straight to its inputs and
							     Launch) and Edit (Build, as a click on the row does) -->
							<span class="rb-lib-acts">
								<!-- PB-7: the alert's own detection (its name) points to this template. PB-11: also when its Shuffle
								     step can't run here (not suggested then; the note in the row says why) -->
								<span
									v-if="!s.saved && p.detection_match"
									class="rbc-tag rbc-tag--ok"
									data-test="lib-detection-tag"
									title="The alert's title names what this template investigates"
								>
									Matches this alert's detection
								</span>
								<span v-if="p.suggested && !(s.key === SUGGESTED_KEY && p.detection_match)" class="rbc-tag rbc-tag--info" data-test="lib-suggested-tag" :title="fitOf(p).title">{{ fitOf(p).word }}</span>
								<!-- what may keep it from running, in a word; the preview says why, in full -->
								<span v-if="mayNotRunRows.get(p.id)" class="rbc-tag rbc-tag--warn" data-test="lib-may-not-run-tag" title="Preview says why">
									<Icon name="carbon:warning-alt" :size="12" />
									{{ MAY_NOT_RUN_WORD }}
								</span>
								<span v-if="shuffleNeedsSetup(p.id)" class="rbc-tag rbc-tag--warn" data-test="lib-shuffle-setup-tag" title="Preview says what is missing">
									<Icon name="carbon:warning-alt" :size="12" />
									Shuffle needs setup
								</span>
								<button
									type="button"
									class="rbc-btn rbc-btn--q rbc-btn--s"
									:class="{ 'rbc-btn--on': previewId === p.id }"
									data-test="lib-preview"
									:data-row="p.id"
									:aria-expanded="previewId === p.id ? 'true' : 'false'"
									:aria-label="`Preview ${visibleText(p.name)}`"
									@click.stop="togglePreview(p.id)"
								>
									<Icon name="carbon:view" :size="13" />
									Preview
								</button>
								<button type="button" class="rbc-btn rbc-btn--pri rbc-btn--s" data-test="lib-run" :aria-label="`Run ${visibleText(p.name)}`" @click.stop="loadPlaybook(p.id, 'run')">
									<Icon :name="rbIcon('carbon:play-filled-alt')" :size="13" />
									Run
								</button>
								<button type="button" class="rbc-btn rbc-btn--s" data-test="lib-edit" :aria-label="`Edit ${visibleText(p.name)}`" @click.stop="loadPlaybook(p.id)">Edit</button>
								<!-- D36: only its creator or an admin may delete a saved playbook: anyone else sees it disabled, with who can -->
								<button
									v-if="s.saved"
									type="button"
									class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-lib-del"
									data-testid="rb-lib-delete"
									:disabled="!canDeletePlaybook(p)"
									:title="deleteTitle(p)"
									:aria-label="`Delete ${visibleText(p.name)}`"
									@click.stop="canDeletePlaybook(p) && deletePlaybook(p)"
								>
									<Icon name="carbon:trash-can" :size="14" />
								</button>
							</span>
						</div>
					</template>

					<template v-if="view === ENTRY_RUNS">
						<!-- RB-18D: a failed read says so (Retry), never "No runs yet."; older runs load on request -->
						<h3 class="rbc-th rb-lib-th" data-test="lib-section" data-key="runs"><span class="rbc-x">Runs, newest first · {{ runsCount }}</span></h3>
						<div v-if="historyShown.loadingFirst" class="rb-lib-empty" data-test="history-loading">{{ HISTORY_LOADING }}</div>
						<div v-else-if="historyShown.empty" class="rb-lib-empty">{{ HISTORY_EMPTY }}</div>
						<!-- DE-9: a past run leads with its playbook's name, then its status as an icon and a word (the shared
						     run-status vocabulary, never a colour alone), its facts, when, and the run id in full -->
						<div v-for="row in recentRows" :key="row.runId" class="rb-lib-item rb-lib-run">
							<button type="button" class="rb-lib-main" @click="openRun(row.runId)">
								<span class="rb-run-text">
									<span class="rb-run-head">
										<span class="rb-run-pb" data-test="rb-run-name">{{ visibleText(row.name) }}</span>
										<StatusChip :view="row.view" class="rb-run-status" data-test="rb-run-status" />
										<span
											v-if="row.simulated"
											class="rbc-tag rbc-tag--warn rb-run-sim"
											title="Launched in simulation mode. Open the run to see what each change action did."
										>
											Simulated
										</span>
										<span v-if="row.needsResume" class="rbc-tag rbc-tag--warn rb-run-resume" title="Interrupted: open it to resume or settle its blocks">
											Needs resume
										</span>
									</span>
									<span class="rb-lib-meta" data-test="rb-run-meta">{{ row.metaText }}</span>
									<span class="rb-run-id" data-test="rb-run-id"><Breakable :text="row.runId" mono /></span>
								</span>
								<time v-if="row.time" class="rb-run-time" :datetime="row.time.utc" :title="`UTC ${row.time.utc}`">
									{{ row.timeText }}
								</time>
								<span class="rbc-btn rbc-btn--s rb-run-open">Open</span>
							</button>
							<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-lib-del" title="Copy run id" aria-label="Copy run id" @click.stop="copyRunId(row.runId)">
								<Icon name="carbon:copy" :size="14" />
							</button>
						</div>
						<RunHistoryMore class="rb-lib-note" :state="historyState" :count="history.length" @retry="loadHistory?.()" @older="loadOlderHistory?.()" />
					</template>

					<!-- SB-27D: Shuffle's use-cases offered as templates (one customer picked; read once opened). Always mounted,
					     so what it read and what was opened in it stay while another entry is shown. -->
					<div v-show="view === ENTRY_USECASES || view === VIEW_SEARCH" class="rb-lib-usecases">
						<ShuffleUsecases :live="liveCategories" :search="librarySearch" />
					</div>
				</div>
			</div>

			<!-- the previewed row's flow, read only, beside the list (over it on a narrow page): nothing is loaded into the editor -->
			<aside v-if="previewRow" :id="PREVIEW_PANE_ID" class="rbc-pane rb-lib-prev" aria-label="Playbook preview" data-test="lib-preview-pane">
				<div class="rbc-hd">
					<Icon name="carbon:view" :size="16" class="rbc-mu3" />
					<span class="rbc-x">Preview</span>
					<span class="rbc-tag">Read only</span>
					<button
						type="button"
						class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i"
						aria-label="Previous playbook"
						title="Previous playbook"
						:disabled="!previewNeighbours.prev"
						data-test="lib-preview-prev"
						@click="stepPreview(previewNeighbours.prev)"
					>
						<Icon name="carbon:chevron-left" :size="15" />
					</button>
					<button
						type="button"
						class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i"
						aria-label="Next playbook"
						title="Next playbook"
						:disabled="!previewNeighbours.next"
						data-test="lib-preview-next"
						@click="stepPreview(previewNeighbours.next)"
					>
						<Icon name="carbon:chevron-right" :size="15" />
					</button>
					<button
						type="button"
						class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i"
						aria-label="Close the preview"
						title="Close the preview"
						data-test="lib-preview-close"
						@click="closePreview"
					>
						<Icon name="carbon:close" :size="16" />
					</button>
				</div>
				<div class="rbc-pb rb-lib-prev-body">
					<div class="rb-lib-prev-head">
						<h3 class="rb-lib-prev-name" data-test="lib-preview-name">{{ visibleText(previewRow.name) }}</h3>
						<p v-if="previewRow.description" class="rb-lib-prev-desc" data-test="lib-preview-desc" v-text="visibleText(previewRow.description)" />
					</div>
					<LibraryPreview :id="previewRow.id" :name="previewRow.name">
						<template #tags>
							<span v-if="mayNotRunRows.get(previewRow.id)" class="rbc-tag rbc-tag--warn" data-test="lib-preview-may-not-run">
								<Icon name="carbon:warning-alt" :size="12" />
								{{ MAY_NOT_RUN_WORD }}
							</span>
							<span v-if="shuffleNeedsSetup(previewRow.id)" class="rbc-tag rbc-tag--warn" data-test="lib-preview-shuffle-setup">
								<Icon name="carbon:warning-alt" :size="12" />
								Shuffle needs setup
							</span>
							<span v-else-if="previewShuffle" class="rbc-tag">Shuffle</span>
						</template>
						<!-- what the row's tags stand for, in full: what it needs and what this deployment or customer lacks -->
						<template #notes>
							<div v-if="previewShuffle || previewMayNotRun.length || keptRecheck.has(previewRow.id)" class="rb-lib-notes" data-test="lib-preview-notes">
								<!-- RB-12D: a block type it uses (or a sub-playbook's) isn't available on this deployment: the server's fixed reason, as text -->
								<span v-for="row in previewMayNotRun" :key="`mnr-${row.type}`" class="rb-lib-shuffle-missing" data-test="lib-may-not-run">
									<Icon name="carbon:warning-alt" :size="12" />
									<span><strong>{{ MAY_NOT_RUN_WORD }}</strong> · {{ visibleText(row.label) }}: {{ visibleText(row.reason) }}</span>
								</span>
								<template v-if="previewShuffle">
									<span class="rb-lib-shuffle" data-test="lib-shuffle-uses">{{ visibleText(previewShuffle.uses) }}</span>
									<span v-if="libraryChecking" class="rb-lib-shuffle" data-test="lib-shuffle-checking">{{ libraryCheckingText }}</span>
									<span v-if="previewShuffle.missing" class="rb-lib-shuffle-missing" data-test="lib-shuffle-missing">
										<Icon name="carbon:warning-alt" :size="12" />
										<span>{{ visibleText(previewShuffle.missing) }}</span>
									</span>
									<!-- SH10: an "any tool" category this customer's Shuffle has no usable tool for -->
									<span v-for="(m, i) in previewShuffle.missingTools ?? []" :key="`tool${i}`" class="rb-lib-shuffle-missing" data-test="lib-shuffle-missing-tool">
										<Icon name="carbon:warning-alt" :size="12" />
										<span>{{ visibleText(m) }}</span>
									</span>
									<!-- SB-25D: an app it uses whose actions CoPilot didn't read for this customer (a launch refuses it) -->
									<span v-if="previewShuffle.unchecked" class="rb-lib-shuffle-missing" data-test="lib-shuffle-unchecked">
										<Icon name="carbon:warning-alt" :size="12" />
										<span>{{ visibleText(previewShuffle.unchecked) }}</span>
									</span>
								</template>
								<!-- SB-8D: an app it uses has no saved credential in this customer's Shuffle: re-checked here without loading
								     the playbook; kept after a re-check so its answer stays said -->
								<div v-if="previewShuffle?.unready || keptRecheck.has(previewRow.id)" class="rb-lib-recheck" @click.capture="keepRecheck(previewRow.id)">
									<span v-if="previewShuffle?.unready" class="rb-lib-shuffle-missing" data-test="lib-shuffle-unready">
										<Icon name="carbon:warning-alt" :size="12" />
										<span>{{ visibleText(previewShuffle.unready) }}</span>
									</span>
									<ShuffleCredentialRecheck v-if="recheckHere" :key="previewRow.id" needed />
								</div>
							</div>
						</template>
					</LibraryPreview>
					<!-- the quiet facts: who made it and when, what uses it, its tags -->
					<div v-if="previewFacts || previewRow.tags.length" class="rb-lib-prev-more">
						<p v-if="previewFacts" class="rb-lib-prev-facts" data-test="lib-preview-meta">{{ previewFacts }}</p>
						<p v-if="previewRow.tags.length" class="rb-lib-tags" data-test="lib-preview-tags">
							<span v-for="tag in previewRow.tags" :key="tag" class="rbc-tag rb-lib-tag">{{ visibleText(tagLabel(tag)) }}</span>
						</p>
					</div>
				</div>
				<div class="rbc-pf">
					<span class="rbc-x rbc-mu3 rbc-t11">Nothing is opened or changed.</span>
					<button type="button" class="rbc-btn" data-test="lib-preview-edit" :aria-label="`Edit ${visibleText(previewRow.name)}`" @click="loadPlaybook(previewRow.id)">Edit</button>
					<button
						type="button"
						class="rbc-btn rbc-btn--pri"
						data-test="lib-preview-run"
						:aria-label="`Run ${visibleText(previewRow.name)}`"
						@click="loadPlaybook(previewRow.id, 'run')"
					>
						<Icon :name="rbIcon('carbon:play-filled-alt')" :size="14" />
						Run
					</button>
				</div>
			</aside>
		</div>
	</section>
</template>

<script setup lang="ts">
// The saved-playbook library (D18): the editor's start page, in three columns under the alert's context strip
// (board A1). A navigation on the left (For this alert, Saved playbooks, Recent runs, then one entry per scenario
// the starter templates carry, and Shuffle's use-cases: libraryNav.ts), the open entry's rows in the middle, and the
// previewed row's flow on the right. A typed search lists every match at once until an entry is picked.
// A row opens in Build (a click, or Edit) or in Run (its Run button). It holds the name, one line of the description
// (More shows the rest) and short tags; why it may not run, what its Shuffle steps need (with the credential re-check),
// its facts and its tags are in the preview. No collapse draws its own ellipsis, run ids show in
// full with Copy. All state comes from the builder context. Every string from the API is a text node (visibleText /
// Breakable), never markup.
import type { LibrarySection } from "./libraryNav"
import type { LibraryShuffleView } from "./shuffle"
import type { PlaybookSummary, ShuffleCategory } from "@/types/playbooks.d"
import { useMessage } from "naive-ui"
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { ENTITY_TYPES, useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { recentRunRow } from "./blockView"
import Breakable from "./Breakable.vue"
import { writeClipboard } from "./clipboard"
import { rbIcon } from "./icons"
import LibraryAlertStrip from "./LibraryAlertStrip.vue"
import { libraryLoadView } from "./libraryLoad"
import LibraryLoadNote from "./LibraryLoadNote.vue"
import { defaultEntry, ENTRY_ALERT, ENTRY_RUNS, ENTRY_USECASES, navEntries, rowTile, sectionsFor, VIEW_SEARCH } from "./libraryNav"
import { libraryMayNotRun, MAY_NOT_RUN_WORD } from "./mayNotRun"
import { HISTORY_EMPTY, HISTORY_LOADING, historyView } from "./runHistory"
import RunHistoryMore from "./RunHistoryMore.vue"
import { libraryShuffleView } from "./shuffle"
import ShuffleCredentialRecheck from "./ShuffleCredentialRecheck.vue"
import { DETECTION_NEEDS_SHUFFLE } from "./shuffleLibrary"
import ShuffleUsecases from "./ShuffleUsecases.vue"
import StatusChip from "./StatusChip.vue"
import { SUGGESTED_KEY, tagLabel } from "./templateGroups"
import { visibleText } from "./untrustedText"

// The row's preview reads the playbook from the API: loaded only when a preview is first opened
const LibraryPreview = defineAsyncComponent(() => import("./LibraryPreview.vue"))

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
	// RB-3: an alert's context is being read (an older test context has none)
	alertLoading
} = useBuilderContext()

const searching = computed(() => librarySearch.value.trim().length > 0)
function clearSearch() {
	librarySearch.value = ""
}

/**
 * RB-31: what the library read left (a failure with nothing held, a stale list, a successful answer); a mock or an
 * older catalogue without it reads as answered, as before.
 */
const libraryShown = computed(() => libraryLoadView(cat?.libraryLoad?.value))
function retryLibrary() {
	void cat?.reload?.("library")
}

// DE-9: Recent runs rows (recentRunRow): the name, the status view, the facts as one line (untrusted names through
// visibleText), and when: local time without milliseconds with its age beside it, the UTC ISO time in the title
// RB-18D: the loading, empty and error states around the rows (an older context without historyState reads as before)
const historyShown = computed(() => historyView(historyState, history.value.length))
/** How many runs are listed; with "+" while older ones can still be loaded. */
const runsCount = computed(() => `${history.value.length}${historyShown.value.canLoadOlder ? "+" : ""}`)

/**
 * The left navigation (libraryNav.ts). A playbook is being chosen for an alert once the builder holds one (or is
 * reading one, or the listing itself marks rows for an alert): "For this alert" is then the first entry and the one
 * opened. The entry shown is the last one picked while it still exists, else the default. A typed search shows every
 * match (VIEW_SEARCH) until an entry is picked; a change of the search shows every match again.
 */
const lists = computed(() => ({
	templates: templates.value,
	shownTemplates: filteredTemplates.value,
	saved: savedPlaybooks.value,
	shownSaved: filteredSavedPlaybooks.value,
	searching: searching.value
}))
const forAlert = computed(
	() => !!alertSummary?.value || !!alertLoading?.value || [...templates.value, ...savedPlaybooks.value].some(p => p.suggested || p.detection_match)
)
const nav = computed(() => navEntries(lists.value, { alert: forAlert.value, runs: runsCount.value }))
const navItems = computed(() => [
	...nav.value.top.map(e => ({ ...e, heading: false })),
	{ key: "templates-heading", label: "", icon: "", count: "", title: "", heading: true },
	...nav.value.templates.map(e => ({ ...e, heading: false }))
])
const picked = ref<string | null>(null)
const everyMatch = ref(searching.value)
watch(librarySearch, () => {
	everyMatch.value = searching.value
})
const entry = computed(() => {
	const all = [...nav.value.top, ...nav.value.templates]
	return all.find(e => e.key === picked.value) ?? all.find(e => e.key === defaultEntry(nav.value, savedPlaybooks.value.length)) ?? all[0]
})
const view = computed(() => (searching.value && everyMatch.value ? VIEW_SEARCH : entry.value.key))
const title = computed(() => (view.value === VIEW_SEARCH ? "Search results" : entry.value.title))
/** Whether the view lists templates and saved playbooks (Recent runs and the use-cases have their own states). */
const listsPlaybooks = computed(() => view.value !== ENTRY_RUNS && view.value !== ENTRY_USECASES)
function pick(key: string) {
	picked.value = key
	everyMatch.value = false
}
function showAllMatches() {
	everyMatch.value = true
}
// a failed read with nothing held lists nothing: the note says why, with no empty section heads under it
const sections = computed<LibrarySection[]>(() => (libraryShown.value.error ? [] : sectionsFor(view.value, lists.value)))
function tileOf(p: PlaybookSummary, s: LibrarySection) {
	return rowTile(p.tags, !s.saved)
}

/**
 * One preview open at a time, in the column beside the list: Preview on a row shows its flow there, a second click (or
 * the column's close button, or Esc) closes it, and Previous / Next step through the rows listed. A row that is no
 * longer listed (another entry, a narrower search) takes its preview with it.
 */
const PREVIEW_PANE_ID = "rb-lib-preview-pane"
const pageRoot = ref<HTMLElement | null>(null)
const previewId = ref<string | null>(null)
const listedRows = computed(() => sections.value.flatMap(s => s.items))
const previewRow = computed(() => listedRows.value.find(p => p.id === previewId.value) ?? null)
const previewNeighbours = computed(() => {
	const ids = [...new Set(listedRows.value.map(p => p.id))]
	const at = previewId.value === null ? -1 : ids.indexOf(previewId.value)
	return { prev: at > 0 ? ids[at - 1] : null, next: at >= 0 && at < ids.length - 1 ? ids[at + 1] : null }
})
watch(previewRow, row => {
	if (!row) previewId.value = null
})
function togglePreview(id: string) {
	previewId.value = previewId.value === id ? null : id
}
function stepPreview(id: string | null) {
	if (id) previewId.value = id
}
/** Closes the preview and hands the focus back to the row's Preview button (the one that opened it). */
function closePreview() {
	const id = previewId.value
	previewId.value = null
	if (!id) return
	nextTick(() => {
		const buttons = pageRoot.value?.querySelectorAll<HTMLElement>("[data-test='lib-preview'][data-row]") ?? []
		for (const b of buttons) {
			if (b.dataset.row === id) {
				b.focus()
				break
			}
		}
	})
}
function onPageKey(e: KeyboardEvent) {
	if (e.key !== "Escape" || !previewId.value || e.defaultPrevented) return
	e.preventDefault()
	e.stopPropagation()
	closePreview()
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
 * SBD-7: while the listing is another customer's (a reload pending or failed after a customer change), its
 * per-customer claims are left out: the row says only what it uses, plus this line.
 */
const libraryChecking = computed(() => !libraryCurrent.value && !!(cat?.shuffleCustomer?.value ?? null))
// RB-31: when the re-read for this customer failed, the note above the list carries a Retry: the preview points at it
const libraryCheckingText = computed(() => {
	if (libraryLoading.value) return "Checking this customer's Shuffle"
	if (libraryShown.value.stale) return "This customer's Shuffle hasn't been checked: use Retry above the list"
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
/** Whether a row's Shuffle step can't run for this customer as it is (the preview's short tag; the row says what is missing). */
function shuffleNeedsSetup(id: string): boolean {
	const v = shuffleViews.value.get(id)
	return !!v && !!(v.missing || v.missingTools?.length || v.unchecked || v.unready)
}
/** The previewed row's notes: its Shuffle view and the block types that may not run. */
const previewShuffle = computed(() => shuffleViews.value.get(previewRow.value?.id ?? "") ?? null)
const previewMayNotRun = computed(() => mayNotRunRows.value.get(previewRow.value?.id ?? "") ?? [])
/** Playbooks whose re-check was used: the control stays there (with its answer) after the "unready" line clears. */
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

// Per-row description show-more: a height cap when collapsed, faded only when the text really overflows (a
// description that fits its line exactly is never faded), and a visible toggle then (the same technique as the
// Apps browser's CatalogRow — never a CSS line clamp). The descriptions are found from one container ref (no per-row
// ref callbacks), so a render never re-registers anything. The page renders its content only once opened, an entry
// mounts its rows when shown, and the rows arrive after the list loads: a ResizeObserver on the container and on
// every description measures again whenever any of them settles or changes size, and a change of the listed rows
// observes the new ones. Its callbacks are coalesced to one measure per frame, and `overflow` is written only when it changed,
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
function toggleDesc(id: string) {
	const next = new Set(openDescs.value)
	if (next.has(id)) next.delete(id)
	else next.add(id)
	openDescs.value = next
	nextTick(measure)
}
// the page opening (its content mounts), the list loading, or the listed rows changing (another entry, a search, the
// preview column taking its width): observe and measure again
watch([panelRoot, filteredTemplates, filteredSavedPlaybooks, libraryLoading, libraryOpen, view, previewId], refresh, { flush: "post" })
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
/** Who a saved playbook is for: its customer, or (none stored) every customer. */
function customerText(p: PlaybookSummary): string {
	return p.customer_code ? `customer ${visibleText(p.customer_code)}` : "all customers"
}
/** Why the server suggests it for the alert, in a few words and in a sentence. */
function fitOf(p: PlaybookSummary): { word: string; title: string } {
	const names = ENTITY_TYPES.filter(e => p.suggest_entities?.includes(e.key)).map(e => (e.label === e.label.toUpperCase() ? e.label : e.label.toLowerCase()))
	const list = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : (names[0] ?? "") // rb-allow-slice: a list of names, all shown
	if (p.suggest_reason === "source") return { word: "Fits the source", title: "Written for the product this alert came from" }
	if (p.suggest_reason === "os") return { word: "Fits the host's OS", title: "Written for the operating system of the alert's host" }
	if (p.suggest_reason === "entities" && list) return { word: names.length > 2 ? `Fits ${names.length} of its inputs` : `Fits the ${list}`, title: `Its blocks use the alert's ${list}` }
	return { word: "Suggested", title: "It fits this alert" }
}
function usedByText(p: PlaybookSummary): string {
	return `Used by ${p.used_by} playbook${p.used_by === 1 ? "" : "s"}`
}
/** The previewed playbook's facts on one line (a template's author isn't a person: "By"). */
const previewFacts = computed(() => {
	const p = previewRow.value
	if (!p) return ""
	const by = p.created_by ? `${p.is_template ? "By" : "Saved by"} ${visibleText(p.created_by)}` : ""
	return [by, p.is_template ? "" : customerText(p), updatedText(p.updated_at), (p.used_by ?? 0) > 0 ? usedByText(p) : ""].filter(Boolean).join(" · ")
})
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
/* the library is a page over the editor (board A1): the alert's strip, then navigation | list | preview */
.rb-lib-page {
	position: absolute; inset: 0; z-index: 10; display: flex; flex-direction: column; min-height: 0;
	background: var(--rb-body); color: var(--rb-fg); font-size: 13px; line-height: 1.35;
	container: rb-lib / inline-size;
}
.rb-lib-cols { position: relative; flex: 1 1 0; min-height: 0; display: flex; }

/* the left navigation */
.rb-lib-nav { width: 216px; flex: none; gap: 2px; padding: 12px 8px; overflow-y: auto; scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent; border-right: 1px solid var(--rb-hair); }
.rb-lib-nav-label { padding: 14px 10px 6px; }
.rb-lib-nav-note { padding: 2px 10px 6px; }
.rb-lib-nav-name { overflow-wrap: anywhere; }
.rb-lib-nav-count { flex: none; font-variant-numeric: tabular-nums; }

/* the open entry: its title and the search, then its rows */
.rb-lib-main-col { flex: 1 1 0; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: var(--rb-body); }
.rb-lib-title-row { flex: none; display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; padding: 14px 16px 10px; }
.rb-lib-heading { flex: 1 1 160px; min-width: 0; margin: 0; font: 600 16px/1.3 var(--rb-disp); overflow-wrap: anywhere; }
.rb-lib-search { width: 280px; max-width: 100%; }
.rb-lib-search-clear {
	display: inline-flex; flex: none; padding: 0; border: 0; border-radius: var(--rb-rs); background: none; color: var(--rb-fg-3); cursor: pointer;
	&:hover { color: var(--rb-fg); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
}
.rb-lib-list { flex: 1 1 0; min-height: 0; overflow-y: auto; scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent; }
.rb-lib-th { margin: 0; padding: 4px 16px; }
.rb-lib-note { margin: 8px 16px; }
.rb-lib-scope { margin: 0; padding: 0 16px 8px; font-size: 12px; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-lib-group-note { margin: 0; padding: 6px 16px; border-bottom: 1px solid var(--rb-hair); font-size: 12px; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-lib-empty { padding: 10px 16px; font-size: 12px; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-lib-usecases { padding: 10px 16px; }

/* a row: its tile, the name over one line of description, how it fits the alert, then Preview / Run / Edit */
.rb-lib-item {
	background: var(--rb-body);
	display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; min-height: 58px; padding: 8px 16px;
	border-bottom: 1px solid var(--rb-hair); color: var(--rb-fg);
	&:hover { background: color-mix(in srgb, var(--rb-fg) 3%, var(--rb-body)); }
	&.on { background: color-mix(in srgb, var(--primary-color) 9%, var(--rb-body)); }
}
.rb-lib-tile { cursor: pointer; }
/* RB-21: the row's content: its load control, More/Less beside its last line, then the note and the facts, as
   siblings; a click anywhere loads */
.rb-lib-body {
	display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: end; gap: 2px 8px; flex: 1 1 220px; min-width: 0; cursor: pointer; text-align: left;
	> * { grid-column: 1 / -1; }
	> .rb-lib-main { grid-column: 1; }
	> .rb-lib-more { grid-column: 2; }
}
.rb-lib-main {
	display: flex; flex-direction: column; gap: 2px; min-width: 0;
	border: none; background: transparent; color: inherit; font: inherit; cursor: pointer; text-align: left; padding: 0;
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: var(--rb-rs); }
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
		max-height: 1.4em; /* rb-clamp: show-more */
		overflow: hidden; /* rb-clamp: show-more */
	}
	/* faded (at the line's end) only when something is hidden: a description that fits its line exactly stays fully readable */
	&.clamped.faded {
		mask-image: linear-gradient(to right, black calc(100% - 64px), transparent);
	}
}
.rb-lib-more { font-size: 12px; font-weight: 600; line-height: 1.4; }
.rb-lib-meta {
	display: flex; flex-wrap: wrap; gap: 0 4px; min-width: 0; overflow-wrap: anywhere;
	font-size: 12px; line-height: 1.4; color: var(--rb-fg-2); font-variant-numeric: tabular-nums;
}
.rb-lib-shuffle { min-width: 0; overflow-wrap: anywhere; font-size: 12px; line-height: 1.4; color: var(--rb-fg-2); }
.rb-lib-shuffle-missing {
	display: flex; align-items: flex-start; gap: 4px; min-width: 0; overflow-wrap: anywhere;
	font-size: 12px; line-height: 1.4; color: var(--rb-ink-warning);
	:deep(svg) { flex: none; margin-top: 2px; }
}
.rb-lib-acts { display: flex; align-items: center; flex-wrap: wrap; justify-content: flex-end; gap: 6px 8px; margin-left: auto; }
.rb-lib-del {
	&[data-testid="rb-lib-delete"]:hover:not(:disabled) { color: var(--rb-ink-error); }
}

/* Recent runs: the run (its playbook, status and facts, when) opens on a click; Copy id beside it */
.rb-lib-run {
	align-items: center;
	.rb-lib-main { flex-direction: row; align-items: center; flex-wrap: wrap; gap: 6px 12px; flex: 1 1 220px; }
	.rb-lib-meta { font-size: 11px; line-height: 1.45; color: var(--rb-fg-3); }
}
.rb-run-text { display: flex; flex-direction: column; gap: 2px; flex: 1 1 200px; min-width: 0; }
.rb-run-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
.rb-run-id { min-width: 0; overflow-wrap: anywhere; font-size: 11px; color: var(--rb-fg-3); }
.rb-run-pb { min-width: 0; overflow-wrap: anywhere; font-size: 13px; font-weight: 600; color: var(--rb-fg); }
.rb-run-time { font: 400 11px/1.3 var(--rb-mono); color: var(--rb-fg-3); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }

/* the preview column */
.rb-lib-prev { width: 360px; flex: none; border-left: 1px solid var(--rb-hair); }
.rb-lib-prev-body { flex: 1 1 0; gap: 10px; overflow-y: auto; scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent; }
.rb-lib-prev-head { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.rb-lib-prev-name { margin: 0; font-size: 14px; font-weight: 600; line-height: 1.3; overflow-wrap: anywhere; }
/* why it may not run and what its Shuffle steps need, then (below the flow) its facts and tags */
.rb-lib-notes, .rb-lib-recheck { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.rb-lib-prev-more { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.rb-lib-prev-facts { margin: 0; font-size: 11px; line-height: 1.45; color: var(--rb-fg-3); overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.rb-lib-tags { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; }
.rb-lib-tag { min-width: 0; flex-shrink: 1; overflow-wrap: anywhere; }
.rb-lib-prev-desc { margin: 0; font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); white-space: pre-wrap; overflow-wrap: anywhere; }

/* a narrow page (a small window, a split screen): the preview opens over the list, as a panel on the right */
@container rb-lib (max-width: 1100px) {
	.rb-lib-prev { position: absolute; top: 0; right: 0; bottom: 0; z-index: 2; max-width: 100%; border-left-color: var(--rb-line); box-shadow: var(--rb-ov-shadow); }
}
/* narrower still: the navigation goes above the list, its entries side by side */
@container rb-lib (max-width: 700px) {
	.rb-lib-cols { flex-direction: column; }
	.rb-lib-nav {
		width: auto; flex-direction: row; flex-wrap: wrap; align-items: center; gap: 2px 4px; padding: 8px;
		overflow-y: visible; border-right: 0; border-bottom: 1px solid var(--rb-hair);
		.rbc-navi { width: auto; }
	}
	.rb-lib-nav-group { display: flex; align-items: center; }
	.rb-lib-nav-label { padding: 4px 10px; }
}
</style>
