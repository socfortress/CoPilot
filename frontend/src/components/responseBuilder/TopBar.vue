<template>
	<div class="rb-topbar">
		<header class="rb-head" :class="{ 'rb-head--covered': pageCovered }">
			<!-- left: where this is. Over the editor: back to the library, then the playbook (its name, its settings, its
			     state). Over a page (the library, Apps): back to the editor when it holds a playbook, then the page. -->
			<div class="rb-head-left">
				<template v-if="pageCovered">
					<template v-if="appsView || nodes.length">
						<button type="button" class="rbc-btn rbc-btn--q rb-back" data-testid="rb-back-editor" @click="backToEditor">
							<Icon name="carbon:chevron-left" :size="16" />
							<span class="rb-back-name">{{ backName }}</span>
						</button>
						<span class="rbc-vs" aria-hidden="true" />
					</template>
					<span v-if="!appsView" class="rbc-tile rbc-cat-write" aria-hidden="true"><Icon name="carbon:flow" :size="15" /></span>
					<h2 class="rb-page-name">{{ appsView ? "Apps" : "Playbooks" }}</h2>
					<!-- the library is one of three places: the playbooks, the apps their blocks come from, the approvals queue -->
					<template v-if="libraryOpen && !appsView">
						<span class="rbc-vs" aria-hidden="true" />
						<nav class="rb-places" aria-label="Playbooks sections">
							<span class="rbc-tab on rb-place" aria-current="page">Playbooks</span>
							<button type="button" class="rbc-tab rb-place" data-testid="rb-open-apps" @click="apps.enterApps()">Apps</button>
							<button
								type="button"
								class="rbc-tab rb-place"
								:class="{ on: approvalsView }"
								:aria-label="approvalsLabel"
								:aria-pressed="approvalsView ? 'true' : 'false'"
								data-testid="rb-approvals"
								@click="approvalsView ? apps.showEditor() : apps.enterApprovals()"
							>
								Approvals
								<span v-if="approvalsBadge" class="rbc-cnt rb-seg-badge" aria-hidden="true">{{ approvalsBadge }}</span>
								<span v-if="promptsBadge" class="rbc-tag rbc-tag--info rb-seg-badge rb-seg-badge--prompt" aria-hidden="true">{{ promptsBadge }}</span>
							</button>
						</nav>
					</template>
				</template>
				<template v-else>
					<button
						type="button"
						class="rbc-btn rbc-btn--q rb-back"
						aria-label="Playbooks: back to the library"
						title="Back to the library"
						data-testid="rb-back-library"
						@click="openLibrary"
					>
						<Icon name="carbon:chevron-left" :size="16" />
						<span class="rb-back-label">Playbooks</span>
					</button>
					<span class="rbc-vs" aria-hidden="true" />
					<!-- the name's field is as wide as the name, between a least and the room the bar has; past that it wraps.
					     The sizer holds the same text, unseen, and gives the box its width -->
					<span class="rb-name-box">
						<span class="rb-name-sizer" aria-hidden="true" data-test="rb-name-sizer">{{ pbName || NAME_PLACEHOLDER }}</span>
						<n-input
							v-model:value="pbName"
							type="textarea"
							class="rb-name-input"
							:autosize="{ minRows: 1, maxRows: nameRows }"
							:maxlength="120"
							:placeholder="NAME_PLACEHOLDER"
							:bordered="false"
							aria-label="Playbook name"
						/>
					</span>
					<button
						type="button"
						class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-settings-btn"
						aria-label="Playbook settings"
						title="Playbook settings: name, description, scope, issues"
						data-testid="rb-playbook-settings"
						@click="openSettings"
					>
						<Icon name="carbon:chevron-down" :size="14" />
					</button>
					<!-- the playbook's state: unsaved changes, then where it comes from and, when saved and unchanged, since when -->
					<span v-if="isDirty" class="rb-dirty" title="This playbook has unsaved changes">
						<span class="rb-dirty-dot" />
						<span class="rb-dirty-text">Unsaved changes</span>
					</span>
					<span class="rb-source-chip" :class="`src-${loadedKind}`" data-testid="rb-source">
						<span class="rb-source-word">{{ sourceLabelText }}</span>
						<span v-if="savedAgo && !isDirty" class="rb-source-ago" data-testid="rb-saved-ago">· saved {{ savedAgo }}</span>
					</span>
				</template>
			</div>

			<!-- centre: the two modes. Build edits the graph; Run launches it and reads the run. -->
			<div v-if="!pageCovered" class="rbc-seg rb-mode" role="group" aria-label="Mode" data-testid="rb-mode">
				<button type="button" class="rbc-seg-opt" :aria-pressed="mode === 'build' ? 'true' : 'false'" data-testid="rb-mode-build" @click="setMode('build')">
					<Icon name="carbon:flow" :size="14" />
					Build
				</button>
				<button type="button" class="rbc-seg-opt" :aria-pressed="mode === 'run' ? 'true' : 'false'" data-testid="rb-mode-run" @click="setMode('run')">
					<Icon :name="rbIcon('carbon:play-filled-alt')" :size="14" />
					Run
				</button>
			</div>

			<!-- right: the one command of each mode (Save in Build; in Run the run's status), then Approvals -->
			<div class="rb-head-actions">
				<template v-if="libraryOpen && !appsView">
					<button type="button" class="rbc-btn rbc-btn--pri" data-testid="rb-new-playbook" @click="newPlaybook">
						<Icon name="carbon:add" :size="15" />
						New playbook
					</button>
				</template>
				<template v-else-if="!pageCovered && mode === 'build'">
					<button
						v-if="issuesChipShown"
						type="button"
						class="rbc-tag rb-issues-chip"
						:class="chipClass"
						:aria-label="`${chipLabel}: open the Playbook tab`"
						data-testid="rb-issues-chip"
						@click="showPlaybookTab()"
					>
						<Icon :name="chipIcon" :size="12" />
						{{ chipText }}
					</button>
					<n-button
						type="primary"
						size="small"
						class="rb-save-btn"
						data-testid="rb-save"
						:title="copyReason ? `${saveLabel} (Ctrl+S): ${copyReason}` : `${saveLabel} (Ctrl+S)`"
						:loading="saving"
						:disabled="!nodes.length"
						:aria-label="`${saveLabel} (Ctrl+S)`"
						@click="saveOrSaveAs"
					>
						<template #icon><Icon name="carbon:save" :size="15" /></template>
						{{ saveLabel }}
					</n-button>
				</template>
				<template v-else-if="!pageCovered">
					<StatusChip v-if="runView" :view="runView" class="rb-run-status" data-testid="rb-run-status" />
					<span v-else class="rbc-tag rb-run-none" data-testid="rb-run-status">
						<Icon name="carbon:play-outline" :size="12" />
						Not launched
					</span>
				</template>
				<button
					v-if="!(libraryOpen && !appsView)"
					type="button"
					class="rbc-btn rbc-btn--ter rb-approvals-btn"
					:class="{ 'rbc-btn--on': approvalsView, 'on': approvalsView }"
					:aria-label="approvalsLabel"
					:aria-pressed="approvalsView ? 'true' : 'false'"
					data-testid="rb-approvals"
					@click="approvalsView ? apps.showEditor() : apps.enterApprovals()"
				>
					<Icon name="carbon:checkmark-outline" :size="15" />
					Approvals
					<span v-if="approvalsBadge" class="rbc-cnt rb-seg-badge" aria-hidden="true">{{ approvalsBadge }}</span>
					<span v-if="promptsBadge" class="rbc-tag rbc-tag--info rb-seg-badge rb-seg-badge--prompt" aria-hidden="true">{{ promptsBadge }}</span>
				</button>
			</div>
		</header>

		<!-- RB-41: the notices, most severe first (noticeStack.ts): only the first one or two expanded, and those that only
		     inform (a waiting run, a simulation) never; the rest behind one "N more notices" line that names each of them and lists them in full when opened. The stack
		     scrolls inside itself before the canvas ever drops under half the window. -->
		<div class="rb-notices" :class="{ 'rb-notices--any': noticesAny }" data-testid="rb-notices">
			<!-- RB-28D: the open run can no longer be read by this analyst (its read answered 404); always mounted and first, so
			     its live region is never remounted (and announced again) when the stack changes -->
			<RunUnavailableNotice live />
			<!-- what folds is said politely as it changes: a folded notice sits in display: none, where its own live region is silent -->
			<span class="rb-notices-live" role="status" data-testid="rb-notices-live">{{ foldedSummaryText }}</span>
			<!-- RB-40: the plain banners said here, not on the banner itself (rebuilt on every run poll, it would mount with its text
			     already in it and be missed, or be said again): always mounted, so each region exists before its text; a poll with
			     the same banners writes the same string and announces nothing; a folded banner is said here too. A change that may
			     have run live (and CoPilot Actions unavailable) is an alert, the rest polite. -->
			<span class="rb-notices-live" role="alert" data-testid="rb-notices-alert">{{ bannerLive.alert }}</span>
			<span class="rb-notices-live" role="status" data-testid="rb-notices-banners">{{ bannerLive.status }}</span>
			<!-- one keyed list (noticeStack.noticeRows): a notice moving between shown and folded keeps its element, only hidden -->
			<template v-for="row in rows" :key="row.key">
				<div v-if="row.notice === null" class="rb-notices-more">
					<button
						type="button"
						class="rb-notices-toggle"
						:class="foldTone ? `tone-${foldTone}` : ''"
						data-testid="rb-notices-toggle"
						:aria-expanded="noticesOpen ? 'true' : 'false'"
						:aria-controls="foldedIds"
						@click="noticesOpen = !noticesOpen"
					>
						<Icon :name="noticesOpen ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
						<span class="rb-notices-summary">{{ foldedSummaryText }}</span>
						<span class="rb-notices-action">{{ noticesOpen ? "Hide" : "Show" }}</span>
					</button>
				</div>
				<div
					v-else
					v-show="!row.folded || noticesOpen"
					:id="slotId(row.key)"
					class="rb-notice-slot"
					:class="{ 'rb-notice-slot--folded': row.folded }"
					:data-notice-key="row.key"
					:data-rb-folded="row.folded ? 'true' : undefined"
				>
					<!-- D34: an interrupted run's own banner, with Resume when the server offers it -->
					<RunRecoveryBanner v-if="row.notice.kind === 'recovery'" />
					<!-- CF-D1: a run waiting on a person is read again every 30 s; Refresh reads it at once -->
					<RunWaitingBanner v-else-if="row.notice.kind === 'waiting'" />
					<div v-else-if="row.notice.banner" class="rb-banner" :class="`k-${row.notice.banner.kind}`">
						<Icon :name="bannerIcon(row.notice.banner.kind)" :size="14" />
						<span>{{ row.notice.banner.text }}</span>
					</div>
				</div>
			</template>
		</div>

		<!-- Save as copy -->
		<n-modal v-model:show="saveAsOpen" preset="card" class="rb-scope" :style="{ maxWidth: '440px' }" title="Save as a new playbook">
			<div class="rb-saveas">
				<label class="rb-saveas-label" for="rb-saveas-name">Name</label>
				<n-input id="rb-saveas-name" v-model:value="saveName" size="small" placeholder="playbook name" :maxlength="120" @keyup.enter="saveAsCopy(saveName)" />
				<label class="rb-saveas-label" for="rb-saveas-scope">{{ isAdmin ? "Scope" : "Customer" }}</label>
				<!-- RB-22: a long customer name wraps in a menu as wide as it needs, never cut -->
				<n-select
					id="rb-saveas-scope"
					v-bind="WIDE_SELECT"
					v-model:value="scopeModel"
					class="rb-wrap-trigger"
					size="small"
					filterable
					placeholder="Pick a customer"
					:options="scopeOptions"
				/>
				<p v-if="sharedCopyNote" class="rb-saveas-note" data-testid="rb-saveas-shared-note">
					Only an admin can change a shared playbook; this saves a copy for the customer you pick.
				</p>
				<p v-else-if="ownerCopyNote" class="rb-saveas-note" data-testid="rb-saveas-owner-note">
					{{ ownerCopyNote }}
				</p>
				<p v-else-if="!isAdmin && !saveAsScope" class="rb-saveas-note" data-testid="rb-saveas-pick">
					Pick the customer this playbook is for. Only an admin can share a playbook with every customer.
				</p>
			</div>
			<template #footer>
				<div class="rb-saveas-actions">
					<n-button size="small" tertiary @click="saveAsOpen = false">Cancel</n-button>
					<n-button
						size="small"
						type="primary"
						data-testid="rb-saveas-submit"
						:loading="saving"
						:disabled="!saveName.trim() || (!isAdmin && !saveAsScope)"
						@click="saveAsCopy(saveName)"
					>
						{{ saveAsSubmitLabel }}
					</n-button>
				</div>
			</template>
		</n-modal>
	</div>
</template>

<script setup lang="ts">
// The editor's top bar: where this is (back to the library, the playbook's source and editable name, its unsaved
// mark), the two modes (Build | Run), the one command of the mode (Save in Build; in Run the run's status) and
// Approvals with its waiting counts. Everything else has one place elsewhere: the playbook's settings, issues, Save
// as copy, Export and Clear in the right pane's Playbook tab; the run's inputs, Launch, Dry run, Cancel and Post
// summary in the Run pane. Below the bar, the notices (noticeStack.ts) and the Save-as dialog.
import type { Banner } from "./workspace"
import { useWindowSize } from "@vueuse/core"
import { NButton, NInput, NModal, NSelect } from "naive-ui"
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { badgeLabel, badgeText, promptBadgeLabel, promptCountText } from "./approvalsQueue"
import { runStatusView } from "./blockView"
import { rbIcon } from "./icons"
import {
	bannerAnnouncements,
	collectNotices,
	foldedSummary,
	foldedTone,
	nameMaxRows,
	newlyFolded,
	noticeBudget,
	noticeRows,
	planNotices,
	recoveryModel,
	waitingModel
} from "./noticeStack"
import RunRecoveryBanner from "./RunRecoveryBanner.vue"
import RunUnavailableNotice from "./RunUnavailableNotice.vue"
import RunWaitingBanner from "./RunWaitingBanner.vue"
import { WIDE_SELECT } from "./selectMenu"
import StatusChip from "./StatusChip.vue"
import { visibleText } from "./untrustedText"
import { issueTally } from "./validationIssues"

const {
	appsView,
	approvalsView,
	pageCovered,
	libraryOpen,
	closeLibrary,
	clearAll,
	approvalsQueue,
	apps,
	openLibrary,
	nodes,
	banners,
	loadedKind,
	sourceLabelText,
	pbName,
	isDirty,
	issues,
	issueCount,
	saving,
	saveOrSaveAs,
	saveAsCopy,
	saveAsOpen,
	saveName,
	isSavedPlaybook,
	isAdmin,
	canUpdateInPlace,
	scopeOptions,
	saveAsScope,
	pbStoredScope,
	pbCreatedBy,
	issueCheckedClean,
	issueCheckPartial,
	issueCheckedElsewhere,
	runStatus,
	runId,
	runUnavailableNotice,
	runBlockLabel,
	waitReadFailed,
	mode,
	setMode,
	showPlaybookTab,
	pbUpdatedAt
} = useBuilderContext()

// The chevron beside the name: the playbook's own settings live in Build's Playbook tab
function openSettings() {
	if (mode.value !== "build") setMode("build")
	showPlaybookTab()
}

// "saved 2 min ago": a saved playbook's last save, read again every minute. The API's times are naive UTC.
const nowTick = ref(Date.now())
let nowTimer: ReturnType<typeof setInterval> | undefined
onMounted(() => (nowTimer = setInterval(() => (nowTick.value = Date.now()), 60_000)))
onBeforeUnmount(() => clearInterval(nowTimer))
const savedAgo = computed(() => {
	const raw = pbUpdatedAt?.value
	if (!raw || !isSavedPlaybook.value) return ""
	const at = Date.parse(/z|[+-]\d\d:?\d\d$/i.test(raw) ? raw : `${raw}Z`)
	if (!Number.isFinite(at)) return ""
	const min = Math.max(0, Math.floor((nowTick.value - at) / 60_000))
	if (min < 1) return "just now"
	if (min < 60) return `${min} min ago`
	const h = Math.floor(min / 60)
	if (h < 24) return `${h} h ago`
	const d = Math.floor(h / 24)
	return d === 1 ? "yesterday" : `${d} days ago`
})

// D38: the badge counts the approvals this caller may decide (the queue's own read, polled while the page is visible)
// SBD-10: when the server listed only the newest approvals, the count is only what was listed, so it reads "N+"
const approvalsBadge = computed(() => badgeText(approvalsQueue.badge.value, approvalsQueue.badgeMore.value))
// RB-9D: the prompts this caller may answer, a badge of their own ("3 prompts", "200+ prompts"), never added to the
// approvals' count; an older context without them keeps the button exactly as before
const promptCount = computed(() => approvalsQueue.promptBadge?.value ?? 0)
const promptMore = computed(() => approvalsQueue.promptBadgeMore?.value === true)
const promptsBadge = computed(() => {
	const n = promptCount.value
	if (!n) return ""
	return promptMore.value ? `${n}+ prompts` : promptCountText(n)
})
const approvalsLabel = computed(() => {
	const label = badgeLabel(approvalsQueue.badge.value, approvalsQueue.badgeMore.value)
	return promptCount.value ? `${label}, ${promptBadgeLabel(promptCount.value, promptMore.value)}` : label
})

// The chip: red with any error, amber with warnings only, green ONLY after a clean Validate of this very
// graph; "Checked" (neutral) when that Validate could not cover a sub-playbook. With no issue and nothing vouching
// for the graph there is no chip (issuesChipShown): the Playbook tab says "validate again" there.
// RB-31: amber "Checked elsewhere" when the last check was for another customer or alert than a launch sends (its
// Shuffle issues held back): never "nothing listed" for a playbook whose launch would be refused.
const chipTally = computed(() => issueTally(issues.value))
const chipState = computed<"issues" | "clean" | "partial" | "elsewhere">(() => {
	if (issueCount.value) return "issues"
	if (issueCheckedClean.value) return "clean"
	if (issueCheckPartial.value) return "partial"
	return "elsewhere"
})
const chipClass = computed(() => {
	if (chipState.value === "issues") return chipTally.value.errors ? "" : "sev-warning"
	if (chipState.value === "elsewhere") return "sev-warning"
	return chipState.value === "clean" ? "sev-clean" : "sev-neutral"
})
const chipIcon = computed(() => {
	if (chipState.value === "issues" || chipState.value === "elsewhere") return "carbon:warning-alt"
	if (chipState.value === "clean") return "carbon:checkmark-filled"
	return "carbon:checkmark"
})
const chipText = computed(() => {
	const n = issueCount.value
	if (chipState.value === "issues") return `${n} issue${n === 1 ? "" : "s"}`
	if (chipState.value === "clean") return "No issues"
	if (chipState.value === "partial") return "Checked"
	return "Checked elsewhere"
})
const chipLabel = computed(() => {
	const n = issueCount.value
	if (chipState.value === "clean") return "No issues found"
	if (chipState.value === "partial") return "No issues in this graph; sub-playbooks are checked at launch"
	if (chipState.value === "elsewhere") return `Checked elsewhere: ${issueCheckedElsewhere?.value ?? ""}`
	const { errors, warnings } = chipTally.value
	return `${n} issue${n === 1 ? "" : "s"} to fix: ${errors} error${errors === 1 ? "" : "s"}, ${warnings} warning${warnings === 1 ? "" : "s"}`
})
// The chip only counts and opens the Playbook tab, where the issues are listed with Validate.
const issuesChipShown = computed(
	() => !!(issueCount.value || issueCheckedClean.value || issueCheckPartial.value || issueCheckedElsewhere?.value)
)

// DE-9: the run's status in the shared vocabulary (word + icon + tone), as the Run pane and Recent runs say it
const runView = computed(() => {
	const s = runStatus?.value
	if (!s) return null
	return runStatusView(s.status, { dryRun: s.dry_run === true, okCount: s.ok_count, nodeCount: s.node_count, nodes: s.nodes })
})
// Over a page (Apps, the library) the back button names where it returns to: the playbook, or the library
// when the editor is empty
const backName = computed(() => (!nodes.value.length ? "Playbooks" : pbName.value.trim() ? visibleText(pbName.value) : "Untitled playbook"))
function backToEditor() {
	if (appsView.value) {
		apps.showEditor()
		// an empty editor has nothing to show: back from Apps lands on the library
		if (!nodes.value.length) openLibrary()
	} else { closeLibrary()
}
}
// "New playbook": the editor, empty, in Build. A playbook on the canvas is cleared (Clear asks first when it has
// unsaved changes); the library closes either way.
function newPlaybook() {
	if (nodes.value.length) clearAll()
	closeLibrary()
}

const NAME_PLACEHOLDER = "Untitled playbook"
const { height: windowHeight } = useWindowSize()
const unavailable = computed(() => !!runUnavailableNotice?.value)
const noticeList = computed(() =>
	collectNotices({
		banners: banners.value,
		recovery: recoveryModel(runStatus?.value, runId?.value, unavailable.value, id => runBlockLabel?.(id) ?? id),
		waiting: waitingModel(runStatus?.value, runId?.value, unavailable.value),
		// a waiting run whose read failed carries role=alert: never folded where it would be neither seen nor heard
		waitingReadFailed: !!waitReadFailed?.value
	})
)
// RB-41: the name takes at most two rows on a window under 900px tall, four from there (it scrolls inside past that)
const nameRows = computed(() => nameMaxRows(windowHeight.value))
const noticePlan = computed(() => planNotices(noticeList.value, noticeBudget(windowHeight.value, unavailable.value)))
const rows = computed(() => noticeRows(noticePlan.value))
const foldedSummaryText = computed(() => foldedSummary(noticePlan.value.folded, noticePlan.value.shown.length > 0 || unavailable.value))
// RB-40: the banners' own live regions (alert for an error, status for the rest), read from every banner, folded or not
const bannerLive = computed(() => bannerAnnouncements(banners.value))
const foldTone = computed(() => foldedTone(noticePlan.value.folded))
const noticesAny = computed(() => unavailable.value || noticePlan.value.shown.length > 0 || noticePlan.value.folded.length > 0)
const noticesOpen = ref(false)
const SLOT_PREFIX = `rb-notice-${useId()}`
function slotId(key: string): string {
	return `${SLOT_PREFIX}-${key}`
}
const foldedIds = computed(() => noticePlan.value.folded.map(n => slotId(n.key)).join(" "))
// Before the stack re-renders (flush "pre"): nothing folded any more closes the disclosure; a notice about to fold while it
// holds keyboard focus (Refresh, Resume) opens it instead, so the focused control is never hidden from under the analyst.
watch(
	() => noticePlan.value.folded.map(n => n.key),
	(after, before) => {
		if (!after.length) {
			noticesOpen.value = false
			return
		}
		if (noticesOpen.value || typeof document === "undefined") return
		const active = document.activeElement
		const holder = active?.closest?.("[data-notice-key]")?.getAttribute("data-notice-key")
		if (holder && newlyFolded(before ?? [], after).includes(holder)) noticesOpen.value = true
	}
)

const saveLabel = computed(() => (isSavedPlaybook.value && !canUpdateInPlace.value ? "Save as copy" : "Save"))
// RB-32: content that changes inside a row held to the bar's width may not resize the bar, so measure again
// (unref: an older context may not carry every one of them)
const saveAsSubmitLabel = computed(() => (isSavedPlaybook.value || loadedKind.value === "template" ? "Save copy" : "Save"))
const sharedCopyNote = computed(() => !isAdmin.value && isSavedPlaybook.value && pbStoredScope.value === null)
// Another analyst's customer-scoped playbook: only its creator or an admin may change it (R20), so say why Save copies.
const ownerCopyNote = computed(() =>
	isSavedPlaybook.value && !canUpdateInPlace.value && pbStoredScope.value !== null
		? `Only ${pbCreatedBy.value ? visibleText(pbCreatedBy.value) : "its creator"} or an admin can change this playbook; this saves your own copy.`
		: ""
)
// Why the primary button reads "Save as copy" (its title), the same words the modal shows.
const copyReason = computed(() => {
	if (!isSavedPlaybook.value || canUpdateInPlace.value) return ""
	return sharedCopyNote.value ? "Only an admin can change a shared playbook; this saves a copy for the customer you pick." : ownerCopyNote.value
})
// The modal's scope select (the context's options: Shared, "", only for an admin). An admin's null reads as Shared;
// a non-admin's null shows the "Pick a customer" placeholder. What the select shows is what saveAsCopy sends.
const scopeModel = computed({
	get: (): string | null => (isAdmin.value ? (saveAsScope.value ?? "") : saveAsScope.value),
	set: (v: string | null) => {
		saveAsScope.value = v || null
	}
})

// Ctrl/Cmd+S saves (updates in place, else opens Save as) and never lets the browser's own Save dialog open.
function onSaveShortcut(e: KeyboardEvent) {
	if ((e.ctrlKey || e.metaKey) && (e.key === "s" || e.key === "S")) {
		e.preventDefault()
		saveOrSaveAs()
	}
}
onMounted(() => {
	window.addEventListener("keydown", onSaveShortcut)
})
onBeforeUnmount(() => {
	window.removeEventListener("keydown", onSaveShortcut)
})

const BANNER_ICON: Record<Banner["kind"], string> = {
	simulate: "carbon:idea",
	artifacts: "carbon:warning-alt",
	actions: "carbon:warning-alt",
	"simulated-run": "carbon:warning-alt",
	"simulated-run-live": "carbon:warning-filled"
}
function bannerIcon(kind: Banner["kind"]): string {
	return BANNER_ICON[kind]
}
</script>

<style scoped lang="scss">
/* RB-41: the bar, its chip row and the notices never take more than half the builder's window: past that the notices
   scroll inside themselves first (.rb-notices), then the bar, so the canvas keeps at least half the window's height */
.rb-topbar {
	flex-shrink: 0; display: flex; flex-direction: column;
	max-height: max(112px, calc(100% - 50svh)); /* rb-cap: the notices, then the bar, scroll inside so the canvas keeps half the window */
	overflow-y: auto;
	> .rb-head { flex-shrink: 0; }
}

/* one row: where this is on the left, the two modes in the middle, the mode's command and Approvals on the right.
   The three parts are a grid (1fr auto 1fr), so the mode switch stays centred whatever the name's length. */
.rb-head {
	display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); align-items: center; gap: 10px;
	min-height: 48px; padding: 0 12px; background: var(--rb-pane); border-bottom: 1px solid var(--rb-hair);
	font-size: 13px;
	&.rb-head--covered { grid-template-columns: minmax(0, 1fr) auto; }
}
.rb-head-left {
	display: flex; align-items: center; gap: 10px; min-width: 0;
	.rb-back { flex-shrink: 1; min-width: 0; max-width: 100%; padding-left: 6px; }
	.rb-back-name { min-width: 0; overflow-wrap: anywhere; text-align: left; }
	.rb-page-name { margin: 0; font: 600 14px/1.3 var(--rb-disp); }
	/* the library's three places, as tabs the bar's height */
	.rb-places { display: flex; align-items: stretch; align-self: stretch; gap: 16px; min-width: 0; }
	.rb-place { min-height: 48px; margin-bottom: 0; }
	span.rb-place { cursor: default; }
	.rb-name-box { display: grid; flex: 0 1 auto; min-width: 120px; max-width: 560px; }
	/* one line of the name, no height: the box is as wide as it needs, up to its maximum and the room left */
	.rb-name-sizer {
		height: 0; min-width: 0; padding: 0 14px; font: 600 14px/1.3 var(--rb-disp); visibility: hidden;
		overflow: hidden; /* rb-clip: an unseen copy of the name, there to size the field */
		white-space: pre;
	}
	.rb-name-input {
		width: 100%; min-width: 0; font: 600 14px/1.3 var(--rb-disp);
		border-radius: var(--rb-r); transition: box-shadow 0.12s;
		--n-color: transparent; --n-color-focus: transparent;
		:deep(textarea) { overflow-wrap: anywhere; }
		:deep(.n-input__textarea-el), :deep(.n-input__textarea-mirror) { padding-top: 4px; padding-bottom: 4px; }
		/* RB-32: reads as editable on hover */
		&:hover:not(:focus-within) { box-shadow: inset 0 -1px 0 var(--rb-line); }
		/* RB-32: the builder's focus style (spec 7.5); naive draws no focus ring with bordered=false, and a text field
		   matches :focus-visible on every focus */
		&:has(textarea:focus-visible) { outline: 2px solid var(--primary-color); outline-offset: 2px; }
	}
	.rb-settings-btn { margin-left: -6px; }
	.rb-source-chip {
		/* never narrower than its longest word (it would run under the mode switch): the name gives way instead */
		display: inline-flex; flex-wrap: wrap; column-gap: 4px; flex-shrink: 1; min-width: min-content;
		font-size: 12px; line-height: 1.3; color: var(--rb-fg-3);
	}
	.rb-dirty {
		display: inline-flex; align-items: center; gap: 5px; flex-shrink: 0;
		font-size: 12px; font-weight: 500; color: var(--rb-ink-warning);
		.rb-dirty-dot { width: 7px; height: 7px; border-radius: 999px; background: var(--warning-color); }
	}
}
.rb-head-actions {
	display: flex; align-items: center; justify-content: flex-end; gap: 8px; min-width: 0;
	> * { flex-shrink: 0; }
	.rb-save-btn { --n-border-radius: var(--rb-r); font-weight: 600; }
}
/* a narrow bar keeps the commands and drops the words that only decorate */
.rb-topbar { container-type: inline-size; }
@container (max-width: 1000px) {
	.rb-head-left .rb-source-chip { display: none; }
	/* the dot stays; its words are kept for a screen reader */
	.rb-head-left .rb-dirty-text {
		position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; border: 0;
		overflow: hidden; /* rb-clip: sr-only, the dirty mark's words on a narrow bar */
		clip: rect(0, 0, 0, 0); /* rb-clip: sr-only */
		white-space: nowrap; /* rb-nowrap: sr-only */
	}
}
@container (max-width: 820px) {
	.rb-head-left .rb-back-label { display: none; }
	.rb-head { gap: 8px; padding: 0 10px; }
}
@container (max-width: 640px) {
	.rb-head { grid-template-columns: minmax(0, 1fr) auto; row-gap: 6px; padding-top: 6px; padding-bottom: 6px; }
	.rb-head-actions { grid-column: 1 / -1; justify-content: flex-start; flex-wrap: wrap; }
}

/* the issues chip is a tag that opens the Playbook tab: red with an error, amber with warnings, green when clean */
.rb-issues-chip {
	border: 1px solid transparent; cursor: pointer; font-family: inherit;
	color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 16%, transparent);
	&:hover { border-color: currentColor; }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
	/* D22: warnings only (amber), and a clean Validate (green) */
	&.sev-warning { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); }
	&.sev-clean { color: var(--rb-ink-success); background: color-mix(in srgb, var(--success-color) 14%, transparent); }
	/* nothing listed, but nothing vouches for a clean graph either */
	&.sev-neutral { color: var(--rb-fg-2); background: var(--rb-fill); }
}

.rb-notices {
	flex: 0 1 auto; min-height: 0;
	max-height: 40svh; /* rb-cap: the notices scroll inside, every one of them in full */
	overflow-y: auto; overscroll-behavior: contain;
	&.rb-notices--any { min-height: 30px; }
}
.rb-notices-toggle {
	display: flex; align-items: flex-start; gap: 7px; width: 100%; padding: 6px 14px; text-align: left; cursor: pointer;
	font: inherit; font-size: 12px; font-weight: 600; line-height: 1.45; overflow-wrap: anywhere;
	color: var(--rb-fg-2); background: var(--rb-pane); border: 0; border-bottom: 1px solid var(--rb-hair);
	> :first-child { flex-shrink: 0; margin-top: 1px; }
	&:hover { color: var(--rb-fg); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
	.rb-notices-summary { flex: 1; min-width: 0; }
	.rb-notices-action { flex-shrink: 0; color: var(--rb-ink-primary); }
	/* the most severe folded notice's colour, so a folded error never reads as neutral */
	&.tone-error { color: var(--rb-ink-error); box-shadow: inset 3px 0 0 var(--error-color); }
	&.tone-warning { color: var(--rb-ink-warning); box-shadow: inset 3px 0 0 var(--warning-color); }
}
/* the folded line, said to screen readers as it changes (shown on screen by the toggle itself) */
.rb-notices-live {
	position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; border: 0;
	overflow: hidden; /* rb-clip: sr-only, hides no readable text (the toggle shows the same line) */
	clip: rect(0, 0, 0, 0); /* rb-clip: sr-only */
	white-space: nowrap; /* rb-nowrap: sr-only */
}

/* Save as modal */
.rb-saveas { display: grid; grid-template-columns: auto 1fr; align-items: center; gap: 10px 12px; }
.rb-saveas-label { font-size: 12px; font-weight: 600; color: var(--rb-fg-2); }
.rb-saveas-note { margin: 0; font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-saveas-actions { display: flex; justify-content: flex-end; gap: 8px; }

.rb-banner {
	display: flex; align-items: flex-start; gap: 7px; padding: 6px 14px; font-size: 12px; font-weight: 500;
	line-height: 1.45; border-bottom: 1px solid var(--rb-hair); overflow-wrap: anywhere;
	> :first-child { flex-shrink: 0; margin-top: 1px; }
	&.k-simulate { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 10%, transparent); }
	&.k-artifacts { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 10%, transparent); }
	&.k-actions { color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 9%, transparent); }
	/* D26: the open run was simulated; permanent for that run view (not a toast) */
	&.k-simulated-run {
		color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); font-weight: 600;
		box-shadow: inset 3px 0 0 var(--warning-color);
	}
	/* launched simulated, but a change action's result doesn't say it was faked: never claim nothing changed */
	&.k-simulated-run-live {
		color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 12%, transparent); font-weight: 600;
		box-shadow: inset 3px 0 0 var(--error-color);
	}
}
</style>
