<template>
	<div class="rb-topbar">
		<header ref="headEl" class="rb-head" :class="{ 'rb-head--stacked': stacked, 'rb-head--sub': subheadShown }">
			<!-- RB-32: never narrower than TOOLBAR_TITLE_MIN beside the actions; the name wraps inside it instead -->
			<div class="rb-title" :style="titleStyle">
				<Icon name="carbon:flow" :size="20" class="text-primary" />
				<!-- RB-41: on a narrow header the app's name is kept for screen readers only (toolbarOverflow.showAppName) -->
				<span class="rb-app-name" :class="{ 'rb-app-name--sr': !appNameShown }">Playbooks</span>
				<span class="rb-source-chip" :class="`src-${loadedKind}`">{{ sourceLabelText }}</span>
				<n-input
					v-model:value="pbName"
					type="textarea"
					class="rb-name-input"
					:autosize="{ minRows: 1, maxRows: nameRows }"
					:maxlength="120"
					placeholder="Untitled playbook"
					:bordered="false"
					aria-label="Playbook name"
				/>
				<span v-if="isDirty" class="rb-dirty" title="This playbook has unsaved changes">
					<span class="rb-dirty-dot" />
					Unsaved changes
				</span>
			</div>
			<!-- RB-32: the lowest-priority actions fold into ⋯ as the bar narrows (toolbarOverflow.ts), measured on the bar itself -->
			<div ref="actionsEl" class="rb-head-actions" :class="{ 'rb-head-actions--wrap': actionsWrap }">
				<div v-if="!isFolded('view')" class="rb-seg" role="group" aria-label="View" data-rb-fold="view">
					<button type="button" :aria-pressed="editorCovered ? 'false' : 'true'" @click="apps.showEditor()">
						<Icon name="carbon:flow" :size="13" />
						Editor
					</button>
					<button type="button" :aria-pressed="appsView ? 'true' : 'false'" @click="apps.enterApps()">
						<Icon name="carbon:catalog" :size="13" />
						Apps
					</button>
					<!-- D38: the approvals queue, with how many approvals wait for this caller's decision -->
					<button
						type="button"
						class="rb-seg-approvals"
						:aria-pressed="approvalsView ? 'true' : 'false'"
						:aria-label="approvalsLabel"
						@click="apps.enterApprovals()"
					>
						<Icon name="carbon:checkmark-outline" :size="13" />
						Approvals
						<span v-if="approvalsBadge" class="rb-seg-badge" aria-hidden="true">{{ approvalsBadge }}</span>
						<!-- RB-9D: the prompts waiting for this caller's answer, counted apart and in words -->
						<span v-if="promptsBadge" class="rb-seg-badge rb-seg-badge--prompt" aria-hidden="true">{{ promptsBadge }}</span>
					</button>
				</div>
				<n-button v-if="!isFolded('library')" size="small" tertiary data-rb-fold="library" @click="openLibrary">
					<template #icon><Icon name="carbon:catalog" :size="15" /></template>
					Library
				</n-button>
				<n-button v-if="!isFolded('settings')" size="small" tertiary aria-label="Playbook settings" data-rb-fold="settings" @click="settingsOpen = true">
					<template #icon><Icon name="carbon:settings" :size="15" /></template>
					Settings
				</n-button>
				<n-button size="small" tertiary title="Dry run (Ctrl+Enter)" :disabled="!nodes.length || running" @click="launch(true)">
					<template #icon><Icon :name="rbIcon('carbon:play-outline')" :size="15" /></template>
					Dry run
				</n-button>
				<n-button-group>
					<n-button
						type="primary"
						size="small"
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
					<n-dropdown trigger="click" class="rb-scope rb-wrap-menu" :options="saveOptions" @select="onSaveMenu">
						<n-button type="primary" size="small" :disabled="!nodes.length" aria-label="More save options">
							<template #icon><Icon name="carbon:chevron-down" :size="15" /></template>
						</n-button>
					</n-dropdown>
				</n-button-group>
				<n-button type="primary" size="small" :loading="running" :disabled="!nodes.length" @click="launchGuarded">
					<template #icon><Icon name="carbon:play-filled-alt" :size="15" /></template>
					Launch
				</n-button>
				<!-- D33: only when the server says this analyst may cancel the open run (R17 can_cancel) -->
				<n-button
					v-if="canCancelRun"
					size="small"
					type="error"
					secondary
					:loading="deciding?.kind === 'cancel'"
					:disabled="!!deciding"
					@click="cancelRun"
				>
					<template #icon><Icon name="carbon:close-outline" :size="15" /></template>
					Cancel run
				</n-button>
				<n-button
					v-if="summaryButton === 'ready' && !isFolded('summary')"
					size="small"
					tertiary
					data-rb-fold="summary"
					:loading="postingSummary"
					:title="runAlertId ? `Posts a customer-visible comment on alert #${runAlertId}` : undefined"
					@click="postSummary"
				>
					<template #icon><Icon name="carbon:document-add" :size="15" /></template>
					{{ summaryButtonLabel }}
				</n-button>
				<!-- CF-5: once posted, who posted the summary and when, as text that wraps rather than a disabled button -->
				<span
					v-else-if="summaryButton === 'posted' && !isFolded('summary')"
					class="rb-summary-posted"
					data-testid="rb-summary-posted"
					data-rb-fold="summary"
					:title="summaryPostedHint || undefined"
				>
					<Icon name="carbon:checkmark-outline" :size="14" />
					<span>{{ summaryButtonLabel }}</span>
				</span>
				<span class="rb-more">
					<!-- RB-32: the menu wraps an entry's label (rb-wrap-menu, tokens.scss), so a long Approvals entry never runs off -->
					<n-dropdown trigger="click" class="rb-scope rb-wrap-menu" :options="moreOptions" @select="onMore">
						<n-button size="small" tertiary circle :aria-label="moreLabel">
							<template #icon><Icon name="carbon:overflow-menu-horizontal" :size="15" /></template>
						</n-button>
					</n-dropdown>
					<!-- RB-32: with the Approvals button folded into ⋯, its counts stay in sight beside it (⋯'s name says them in words) -->
					<span v-if="viewFolded && approvalsWaiting" class="rb-more-badges" data-testid="rb-more-badges" aria-hidden="true">
						<span v-if="approvalsBadge" class="rb-more-badge">{{ approvalsBadge }}</span>
						<span v-if="promptsBadge" class="rb-more-badge rb-more-badge--prompt">{{ promptsBadge }}</span>
					</span>
				</span>
			</div>
		</header>

		<!-- RB-41: the Issues, alert and blast-radius chips on a row of their own under the name, wrapping; only with a chip -->
		<div v-if="subheadShown" class="rb-subhead" data-testid="rb-subhead">
			<n-popover
				v-if="issuesChipShown"
				:show="issuesOpen"
				trigger="click"
				placement="bottom-start"
				class="rb-scope rb-issues-pop"
				@update:show="onIssuesShow"
			>
				<template #trigger>
					<button
						type="button"
						class="rb-issues-chip"
						:class="chipClass"
						:aria-expanded="issuesOpen ? 'true' : 'false'"
						:aria-label="chipLabel"
					>
						<Icon :name="chipIcon" :size="13" />
						{{ chipText }}
					</button>
				</template>
				<IssuesPanel
					:issues
					:order="runOrderIds"
					:validating
					:checked-clean="issueCheckedClean"
					:checked-partial="issueCheckPartial"
					:checked-elsewhere="issueCheckedElsewhere"
					:can-validate="nodes.length > 0"
					@select="selectIssueBlock"
					@validate="validateNow"
					@close="issuesOpen = false"
				/>
			</n-popover>
			<!-- RB-14: the id links to the alert's page; the name opens the run inputs (a link can't sit inside a button) -->
			<span v-if="alertSummary" class="rb-alert-chip" :title="`Alert #${alertSummary.alert_id}`">
				<Icon name="carbon:warning-alt" :size="13" />
				<AlertLink class="rb-alert-chip-id" :alert-id="alertSummary.alert_id">#{{ alertSummary.alert_id }}</AlertLink>
				<!-- RB-14: the accessible name starts with the visible label (WCAG 2.5.3); an alert without a name shows "Run inputs" -->
				<button type="button" class="rb-alert-chip-open" data-test="alert-chip-open" @click="showRunInputs">
					<span class="rb-alert-chip-name">{{ alertChipLabel }}</span>
					<span class="rb-sr-only">: show the run inputs</span>
				</button>
			</span>
			<span v-if="chips.length" class="rb-blast">
				<span v-for="c in chips" :key="c.key" class="rb-blast-chip" :class="`tone-${c.tone}`">
					<Icon :name="c.icon" :size="12" />
					<span>{{ c.text }}</span>
				</span>
			</span>
		</div>

		<!-- RB-41: the notices, most severe first (noticeStack.ts): only the first one or two expanded on a short window, the
		     rest behind one "N more notices" line that names each of them and lists them in full when opened. The stack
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
// The editor's top bar (SOAR_BUILDER_DESIGN.md section 2.1; D18): the editable playbook name, the source
// chip, the unsaved-changes marker, the Issues chip, the alert and blast-radius chips, the Editor | Apps
// switch, Library, Settings, Dry run, the Save split (Save / Save as copy / Export JSON), Launch, Post
// summary and a ⋯ menu, with the banners beneath. All state comes from the builder context; nothing is
// owned here. Save (Ctrl/Cmd+S) updates a saved playbook in place and otherwise opens Save as.
// D22: the Issues chip is the ONE issues surface: its popover hosts IssuesPanel (D18's client checks merged
// with the server's validation issues), the ⋯ menu's "Validate playbook" asks the server, and a clean check
// reads "No issues".
// RB-32: the actions fold into ⋯ by priority (toolbarOverflow.ts) as the bar narrows, so they keep one row and ⋯ never
// wraps alone; Dry run, Save, Launch and Cancel run never fold, and every folded action is in ⋯ with its own label.
import type { DropdownDividerOption, DropdownOption } from "naive-ui"
import type { ToolbarFoldId } from "./toolbarOverflow"
import type { Banner } from "./workspace"
import { useResizeObserver, useWindowSize } from "@vueuse/core"
import { NButton, NButtonGroup, NDropdown, NInput, NModal, NPopover, NSelect } from "naive-ui"
import { computed, h, nextTick, onBeforeUnmount, onMounted, ref, unref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import AlertLink from "./AlertLink.vue"
import { badgeLabel, badgeText, promptBadgeLabel, promptCountText } from "./approvalsQueue"
import { rbIcon } from "./icons"
import IssuesPanel from "./IssuesPanel.vue"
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
import { isToolbarFoldId, planToolbarLayout, showAppName, TOOLBAR_FOLD_ORDER, TOOLBAR_TITLE_MIN } from "./toolbarOverflow"
import { visibleText } from "./untrustedText"
import { issueTally } from "./validationIssues"

const {
	alertSummary,
	chips,
	appsView,
	approvalsView,
	editorCovered,
	approvalsQueue,
	apps,
	showRunInputs,
	openLibrary,
	nodes,
	running,
	launch,
	summaryButton,
	summaryButtonLabel,
	summaryPostedHint,
	postingSummary,
	runAlertId,
	postSummary,
	clearAll,
	banners,
	// D18
	loadedKind,
	sourceLabelText,
	pbName,
	isDirty,
	issues,
	issueCount,
	selectIssueBlock,
	settingsOpen,
	saving,
	saveOrSaveAs,
	openSaveAs,
	saveAsCopy,
	exportJson,
	saveAsOpen,
	saveName,
	launchGuarded,
	// D36
	isSavedPlaybook,
	isAdmin,
	canUpdateInPlace,
	scopeOptions,
	saveAsScope,
	pbStoredScope,
	pbCreatedBy,
	// D22
	issuesOpen,
	validating,
	validateNow,
	issueCheckedClean,
	issueCheckPartial,
	// RB-31: an older context may lack it (undefined reads as none)
	issueCheckedElsewhere,
	runOrderIds,
	// D33
	canCancelRun,
	cancelRun,
	deciding,
	// RB-41: the notice stack counts the run's own banners (an older context may lack them: read with ?.)
	runStatus,
	runId,
	runUnavailableNotice,
	runBlockLabel,
	waitReadFailed
} = useBuilderContext()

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
// graph; "Checked" (neutral) when that Validate could not cover a sub-playbook; a neutral "Issues" when the
// list is empty but nothing vouches for it (fixed since the last check, or a refusal whose issues went stale).
// RB-31: amber "Checked elsewhere" when the last check was for another customer or alert than a launch sends (its
// Shuffle issues held back): never "nothing listed" for a playbook whose launch would be refused.
const chipTally = computed(() => issueTally(issues.value))
const chipState = computed<"issues" | "clean" | "partial" | "elsewhere" | "unchecked">(() => {
	if (issueCount.value) return "issues"
	if (issueCheckedClean.value) return "clean"
	if (issueCheckPartial.value) return "partial"
	if (issueCheckedElsewhere?.value) return "elsewhere"
	return "unchecked"
})
const chipClass = computed(() => {
	if (chipState.value === "issues") return chipTally.value.errors ? "" : "sev-warning"
	if (chipState.value === "elsewhere") return "sev-warning"
	return chipState.value === "clean" ? "sev-clean" : "sev-neutral"
})
const chipIcon = computed(() => {
	if (chipState.value === "issues" || chipState.value === "elsewhere") return "carbon:warning-alt"
	if (chipState.value === "clean") return "carbon:checkmark-filled"
	if (chipState.value === "partial") return "carbon:checkmark"
	return "carbon:information"
})
const chipText = computed(() => {
	const n = issueCount.value
	if (chipState.value === "issues") return `${n} issue${n === 1 ? "" : "s"}`
	if (chipState.value === "clean") return "No issues"
	if (chipState.value === "partial") return "Checked"
	if (chipState.value === "elsewhere") return "Checked elsewhere"
	return "Issues"
})
const chipLabel = computed(() => {
	const n = issueCount.value
	if (chipState.value === "clean") return "No issues found"
	if (chipState.value === "partial") return "No issues in this graph; sub-playbooks are checked at launch"
	if (chipState.value === "elsewhere") return `Checked elsewhere: ${issueCheckedElsewhere?.value ?? ""}`
	if (chipState.value === "unchecked") return "Issues: nothing listed; validate again to confirm"
	const { errors, warnings } = chipTally.value
	return `${n} issue${n === 1 ? "" : "s"} to fix: ${errors} error${errors === 1 ? "" : "s"}, ${warnings} warning${warnings === 1 ? "" : "s"}`
})
function onIssuesShow(v: boolean) {
	issuesOpen.value = v
}

// RB-41: the chips sit on a row of their own under the name (.rb-subhead), shown only when one of them is
const issuesChipShown = computed(
	() => !!(issueCount.value || issueCheckedClean.value || issueCheckPartial.value || issueCheckedElsewhere?.value || issuesOpen.value)
)
const subheadShown = computed(() => issuesChipShown.value || !!alertSummary.value || chips.value.length > 0)

// RB-41: the notices, most severe first; one expanded under a 900px window, two from there (noticeStack.noticeBudget),
// the rest behind one disclosure. RunRecoveryBanner and RunWaitingBanner render from the same models counted here.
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
const foldedSummaryText = computed(() => foldedSummary(noticePlan.value.folded))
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

// RB-32: the priority overflow. The bar's own width (a ResizeObserver on the header, never the window's) decides which
// actions fold into ⋯; each foldable action's width is cached while it is shown, so it can come back when room returns.
// The actions are planned against what the title leaves at its minimum (planToolbarLayout), since the two share a row.
const headEl = ref<HTMLElement | null>(null)
const actionsEl = ref<HTMLElement | null>(null)
const folded = ref<ToolbarFoldId[]>([])
const actionsWrap = ref(false)
const stacked = ref(false)
const appNameShown = ref(true)
// min(): a header narrower than the minimum (stacked by then) never pushes the title past its edge
const titleStyle = { minWidth: `min(${TOOLBAR_TITLE_MIN}px, 100%)` }
const foldWidths: Partial<Record<ToolbarFoldId, number>> = {}
let frame = 0
// Post summary is foldable only while it shows (a summary ready to post, or posted)
const foldPresent = computed(() =>
	TOOLBAR_FOLD_ORDER.filter(id => id !== "summary" || summaryButton.value === "ready" || summaryButton.value === "posted")
)
function isFolded(id: ToolbarFoldId): boolean {
	return folded.value.includes(id)
}
function measureBar() {
	const head = headEl.value
	const row = actionsEl.value
	if (!head || !row) return
	const cs = getComputedStyle(head)
	const headWidth = head.clientWidth - (Number.parseFloat(cs.paddingLeft) || 0) - (Number.parseFloat(cs.paddingRight) || 0)
	for (const el of Array.from(row.querySelectorAll<HTMLElement>("[data-rb-fold]"))) {
		const id = el.dataset.rbFold
		if (isToolbarFoldId(id) && el.offsetWidth > 0) foldWidths[id] = el.offsetWidth
	}
	const plan = planToolbarLayout({
		headWidth,
		titleMin: TOOLBAR_TITLE_MIN,
		headGap: Number.parseFloat(cs.columnGap) || 12,
		childWidths: (Array.from(row.children) as HTMLElement[]).map(k => k.offsetWidth),
		gap: Number.parseFloat(getComputedStyle(row).columnGap) || 8,
		folded: folded.value,
		present: foldPresent.value,
		widths: foldWidths
	})
	appNameShown.value = showAppName(headWidth)
	if (plan.folded.join() !== folded.value.join()) folded.value = plan.folded
	actionsWrap.value = plan.wrap
	stacked.value = plan.stacked
}
function scheduleMeasure() {
	if (frame) return
	frame = requestAnimationFrame(() => {
		frame = 0
		measureBar()
	})
}
useResizeObserver(headEl, scheduleMeasure)
useResizeObserver(actionsEl, scheduleMeasure)

const viewFolded = computed(() => isFolded("view"))
const approvalsWaiting = computed(() => !!approvalsBadge.value || !!promptsBadge.value)
// ⋯ names what waits when the Approvals button is folded into it, so the count is still announced
const moreLabel = computed(() => (viewFolded.value && approvalsWaiting.value ? `More actions (${approvalsLabel.value})` : "More actions"))

type MoreOption = DropdownOption | DropdownDividerOption
const foldIcon = (name: string) => () => h(Icon, { name, size: 15 })
const foldedOptions = computed<MoreOption[]>(() => {
	const out: MoreOption[] = []
	if (viewFolded.value) {
		const showing = (on: boolean) => (on ? " (showing)" : "")
		out.push(
			{ label: `Editor${showing(!editorCovered.value)}`, key: "fold-editor", icon: foldIcon("carbon:flow") },
			{ label: `Apps${showing(appsView.value)}`, key: "fold-apps", icon: foldIcon("carbon:catalog") },
			{
				label: `${approvalsWaiting.value ? approvalsLabel.value : "Approvals"}${showing(approvalsView.value)}`,
				key: "fold-approvals",
				icon: foldIcon("carbon:checkmark-outline")
			}
		)
	}
	if (isFolded("library")) out.push({ label: "Library", key: "fold-library", icon: foldIcon("carbon:catalog") })
	if (isFolded("settings")) out.push({ label: "Settings", key: "fold-settings", icon: foldIcon("carbon:settings") })
	if (isFolded("summary") && summaryButton.value === "ready") {
		out.push({
			label: summaryButtonLabel.value,
			key: "fold-summary",
			disabled: postingSummary.value,
			props: runAlertId.value ? { title: `Posts a customer-visible comment on alert #${runAlertId.value}` } : undefined,
			icon: foldIcon("carbon:document-add")
		})
	} else if (isFolded("summary") && summaryButton.value === "posted") {
		// who posted the summary and when: an entry the arrow keys reach (a render or disabled entry is skipped), so it is
		// still read out once folded; choosing it does nothing. Its label wraps (rb-wrap-menu), its detail is the title.
		out.push({
			label: summaryButtonLabel.value,
			key: "fold-summary-posted",
			props: summaryPostedHint.value ? { title: summaryPostedHint.value } : undefined,
			icon: () => h(Icon, { name: "carbon:checkmark-outline", size: 15, style: { color: "var(--rb-ink-success)" } })
		})
	}
	if (out.length) out.push({ type: "divider", key: "fold-divider" })
	return out
})

const moreOptions = computed<MoreOption[]>(() => [
	...foldedOptions.value,
	{
		label: "Validate playbook",
		key: "validate",
		disabled: !nodes.value.length || validating.value,
		icon: () => h(Icon, { name: "carbon:checkmark", size: 15 })
	},
	{
		label: "Clear playbook",
		key: "clear",
		disabled: !nodes.value.length,
		icon: () => h(Icon, { name: "carbon:trash-can", size: 15 })
	}
])
function onMore(key: string) {
	if (key === "validate") validateNow()
	else if (key === "clear") clearAll()
	else if (key === "fold-editor") apps.showEditor()
	else if (key === "fold-apps") apps.enterApps()
	else if (key === "fold-approvals") apps.enterApprovals()
	else if (key === "fold-library") openLibrary()
	else if (key === "fold-settings") settingsOpen.value = true
	else if (key === "fold-summary") postSummary()
}

const saveOptions = computed(() => [
	{ label: "Save as copy", key: "saveas", icon: () => h(Icon, { name: "carbon:copy", size: 15 }) },
	{ label: "Export JSON", key: "export", icon: () => h(Icon, { name: "carbon:download", size: 15 }) }
])
function onSaveMenu(key: string) {
	if (key === "saveas") openSaveAs()
	else if (key === "export") exportJson()
}

// D36: Save updates in place only when the PUT can succeed (useBuilder.canUpdateInPlace); a non-admin on a shared
// or another analyst's playbook gets "Save as copy", which opens the modal with a customer picker.
// RB-14: the chip button's visible label (and the start of its accessible name): the alert's name, else "Run inputs"
const alertChipLabel = computed(() => {
	const name = alertSummary.value?.alert_name
	return typeof name === "string" && name.trim() ? visibleText(name) : "Run inputs"
})
const saveLabel = computed(() => (isSavedPlaybook.value && !canUpdateInPlace.value ? "Save as copy" : "Save"))
// RB-32: content that changes inside a row held to the bar's width may not resize the bar, so measure again
// (unref: an older context may not carry every one of them)
watch(
	() => [foldPresent.value, unref(summaryButtonLabel), saveLabel.value, approvalsBadge.value, promptsBadge.value, unref(canCancelRun), unref(running)],
	() => nextTick(measureBar)
)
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
	nextTick(measureBar)
})
onBeforeUnmount(() => {
	window.removeEventListener("keydown", onSaveShortcut)
	if (frame) cancelAnimationFrame(frame)
	frame = 0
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
	> .rb-head, > .rb-subhead { flex-shrink: 0; }
}

/* RB-32: the title and the actions share one row (nowrap): the title takes what the actions leave, never less than
   TOOLBAR_TITLE_MIN (its inline min-width), and its name wraps inside it (RB-41: the chips have a row of their own). The actions are planned to fit beside
   it (toolbarOverflow.ts:planToolbarLayout); only when even the actions that never fold don't fit (a header under about
   620px) does the title take a row of its own (--stacked) and the actions the full width of the next. */
.rb-head {
	display: flex; align-items: center; justify-content: space-between; flex-wrap: nowrap; gap: 12px; row-gap: 8px;
	padding: 10px 14px; border-bottom: 1px solid var(--rb-line);
	&.rb-head--stacked {
		flex-wrap: wrap;
		.rb-title { flex: 1 1 100%; }
		.rb-head-actions { flex: 1 1 100%; }
	}
	/* RB-41: the chip row below continues the header; the line moves under it */
	&.rb-head--sub { border-bottom-color: transparent; padding-bottom: 6px; }
	.rb-title {
		display: flex; align-items: center; flex-wrap: wrap; gap: 8px; row-gap: 6px; flex: 1 1 auto; font-size: 15px; font-weight: 600;
		.rb-app-name { min-width: 0; overflow-wrap: anywhere; }
		/* RB-41: kept for screen readers on a narrow header (the icon and the page still say where this is) */
		.rb-app-name--sr {
			position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; border: 0;
			overflow: hidden; /* rb-clip: sr-only, the app's name on a narrow header (no playbook text) */
			clip: rect(0, 0, 0, 0); /* rb-clip: sr-only */
			white-space: nowrap; /* rb-nowrap: sr-only */
		}
		.rb-source-chip {
			flex-shrink: 0; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
			padding: 2px 8px; border: 1px solid transparent; border-radius: 999px; color: var(--rb-fg-2); background: var(--rb-sunken);
			&.src-saved { color: var(--rb-ink-success); background: color-mix(in srgb, var(--success-color) 14%, transparent); }
			&.src-template { color: var(--rb-ink-info); background: color-mix(in srgb, var(--info-color) 14%, transparent); }
			&.src-run { color: var(--rb-ink-primary); background: color-mix(in srgb, var(--primary-color) 14%, transparent); }
		}
		.rb-name-input {
			min-width: 160px; max-width: 360px; font-size: 16px; font-weight: 600;
			border-radius: var(--border-radius); transition: box-shadow 0.12s;
			:deep(textarea) { overflow-wrap: anywhere; }
			/* RB-32: reads as editable on hover */
			&:hover:not(:focus-within) { box-shadow: inset 0 -1px 0 var(--rb-line); }
			/* RB-32: the builder's focus style (spec 7.5); naive draws no focus ring with bordered=false, and a text field
			   matches :focus-visible on every focus */
			&:has(textarea:focus-visible) { outline: 2px solid var(--primary-color); outline-offset: 2px; }
		}
		.rb-dirty {
			display: inline-flex; align-items: center; gap: 5px; flex-shrink: 0;
			font-size: 11.5px; font-weight: 600; color: var(--rb-ink-warning);
			.rb-dirty-dot { width: 7px; height: 7px; border-radius: 999px; background: var(--warning-color); }
		}
	}
	/* RB-32: one row that never wraps; the lowest-priority actions fold into ⋯ instead (toolbarOverflow.ts). Only when
	   Dry run, Save, Launch, Cancel run and ⋯ alone don't fit the full width (a bar under about 400px) does it wrap (--wrap). */
	.rb-head-actions {
		display: flex; align-items: center; flex-wrap: nowrap; gap: 8px; margin-left: auto; justify-content: flex-end;
		flex: 0 0 auto; min-width: 0; max-width: 100%;
		> * { flex-shrink: 0; }
		&.rb-head-actions--wrap { flex-wrap: wrap; }
	}
	.rb-summary-posted {
		display: inline-flex; align-items: flex-start; gap: 5px; min-width: 0; max-width: 100%; overflow-wrap: anywhere;
		font-size: 12px; font-weight: 600; line-height: 1.4; color: var(--rb-ink-success);
		:deep(svg) { flex-shrink: 0; margin-top: 1px; }
		span { min-width: 0; }
	}
}

/* RB-41: the Issues, alert and blast-radius chips, a row of their own under the name that wraps */
.rb-subhead {
	display: flex; align-items: center; flex-wrap: wrap; gap: 6px; row-gap: 5px; min-width: 0;
	padding: 0 14px 8px; border-bottom: 1px solid var(--rb-line);
	.rb-issues-chip {
		display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0; cursor: pointer;
		font-size: 11px; font-weight: 600; padding: 2px 9px; border-radius: 999px;
		color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 12%, transparent);
		border: 1px solid color-mix(in srgb, var(--error-color) 30%, transparent);
		&:hover { border-color: var(--error-color); }
		&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
		/* D22: warnings only (amber), and a clean Validate (green) */
		&.sev-warning {
			color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 12%, transparent);
			border-color: color-mix(in srgb, var(--warning-color) 30%, transparent);
			&:hover { border-color: var(--warning-color); }
		}
		&.sev-clean {
			color: var(--rb-ink-success); background: color-mix(in srgb, var(--success-color) 12%, transparent);
			border-color: color-mix(in srgb, var(--success-color) 30%, transparent);
			&:hover { border-color: var(--success-color); }
		}
		/* nothing listed, but nothing vouches for a clean graph either */
		&.sev-neutral {
			color: var(--rb-fg-2); background: var(--rb-surface);
			border-color: var(--rb-line);
			&:hover { border-color: var(--primary-color); }
		}
	}
	.rb-alert-chip {
		display: inline-flex; align-items: center; flex-wrap: wrap; gap: 5px; max-width: 100%; min-width: 0;
		padding: 2px 9px; border: 1px solid var(--rb-line); border-radius: 999px; text-align: left;
		background: color-mix(in srgb, var(--primary-color) 8%, var(--rb-surface)); color: var(--rb-fg);
		font-size: 11px; font-weight: 600; transition: border-color 0.12s;
		.rb-alert-chip-id { font-weight: 700; color: var(--rb-ink-primary); }
		.rb-alert-chip-open {
			min-width: 0; padding: 0; border: 0; background: none; color: inherit; font: inherit; text-align: left;
			overflow-wrap: anywhere; cursor: pointer;
			&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; border-radius: 2px; }
		}
		.rb-alert-chip-name { min-width: 0; overflow-wrap: anywhere; }
		.rb-sr-only {
			position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; border: 0;
			overflow: hidden; /* rb-clip: sr-only, hides no readable text (the button's visible label is shown) */
			clip: rect(0, 0, 0, 0); /* rb-clip: sr-only */
			white-space: nowrap; /* rb-nowrap: sr-only */
		}
		&:hover, &:focus-within { border-color: var(--primary-color); }
	}
	.rb-blast {
		display: inline-flex; align-items: center; flex-wrap: wrap; gap: 5px; margin-left: 2px; min-width: 0; max-width: 100%;
		.rb-blast-chip {
			display: inline-flex; align-items: center; gap: 4px; min-width: 0; overflow-wrap: anywhere;
			font-size: 11px; font-weight: 600; padding: 2px 8px; border: 1px solid transparent; border-radius: 999px;
			color: var(--rb-fg-2); background: var(--rb-sunken);
			&.tone-primary { color: var(--rb-ink-primary); background: color-mix(in srgb, var(--primary-color) 14%, transparent); }
			&.tone-warning { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); }
			&.tone-error { color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 14%, transparent); }
		}
	}
}

/* RB-41: the notices: scrolls inside itself once the bar reaches its cap, never shorter than one line while it holds one */
.rb-notices {
	flex: 0 1 auto; min-height: 0;
	max-height: 40svh; /* rb-cap: the notices scroll inside, every one of them in full */
	overflow-y: auto; overscroll-behavior: contain;
	&.rb-notices--any { min-height: 30px; }
}
.rb-notices-toggle {
	display: flex; align-items: flex-start; gap: 7px; width: 100%; padding: 6px 14px; text-align: left; cursor: pointer;
	font: inherit; font-size: 12px; font-weight: 600; line-height: 1.45; overflow-wrap: anywhere;
	color: var(--rb-fg-2); background: var(--rb-sunken); border: 0; border-bottom: 1px solid var(--rb-line);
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

/* Editor | Apps segmented control */
.rb-seg {
	display: inline-flex; flex-wrap: wrap; align-items: center; gap: 2px; padding: 2px;
	border: 1px solid var(--rb-line); border-radius: 7px; background: var(--rb-sunken);
	button {
		display: inline-flex; align-items: center; gap: 4px; padding: 2px 9px; border: none; border-radius: 5px;
		background: transparent; color: var(--rb-fg-2); font-size: 12px; font-weight: 600; cursor: pointer;
		min-height: 22px; line-height: 1.25;
		&[aria-pressed="true"] { background: var(--rb-surface); color: var(--rb-fg); box-shadow: var(--rb-card-shadow); }
		&:hover:not([aria-pressed="true"]):not(:disabled):not([aria-disabled="true"]) { color: var(--rb-fg); background: var(--rb-hover); }
		&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
	}
}

/* D38: how many approvals wait for this caller, the full number; RB-32: the same badges beside ⋯ once folded */
.rb-seg-badge, .rb-more-badge {
	display: inline-flex; align-items: center; justify-content: center; min-width: 16px; padding: 0 5px;
	border-radius: 999px; font-size: 11px; font-weight: 700; font-variant-numeric: tabular-nums;
	color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 16%, transparent);
}
/* RB-9D: the prompts' own badge, in words and another tint than the approvals' */
.rb-seg-badge--prompt, .rb-more-badge--prompt {
	color: var(--rb-ink-info); background: color-mix(in srgb, var(--info-color) 16%, transparent);
}

/* RB-32: ⋯ and, with the Approvals button folded into it, its counts (decoration: the button's name says them) */
.rb-more {
	display: inline-flex; align-items: center; gap: 4px;
	.rb-more-badges { display: inline-flex; align-items: center; gap: 3px; pointer-events: none; }
}

/* Save as modal */
.rb-saveas { display: grid; grid-template-columns: auto 1fr; align-items: center; gap: 10px 12px; }
.rb-saveas-label { font-size: 12px; font-weight: 600; color: var(--rb-fg-2); }
.rb-saveas-note { margin: 0; font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-saveas-actions { display: flex; justify-content: flex-end; gap: 8px; }

.rb-banner {
	display: flex; align-items: flex-start; gap: 7px; padding: 6px 14px; font-size: 12px; font-weight: 500;
	line-height: 1.45; border-bottom: 1px solid var(--rb-line); overflow-wrap: anywhere;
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
