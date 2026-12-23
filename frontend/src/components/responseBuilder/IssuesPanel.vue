<template>
	<div class="rb-issues-panel rb-scope" :class="{ 'rb-issues-panel--float': closable }" role="region" aria-label="Playbook issues">
		<div class="rb-issues-head">
			<span class="rbc-lb rb-issues-title">Issues</span>
			<span class="rb-issues-tally" :class="issues.length ? (tally.errors ? 'sev-error' : 'sev-warning') : checkedClean ? 'sev-clean' : 'sev-neutral'">
				<Icon :name="issues.length ? 'carbon:warning-alt-filled' : checkedClean ? 'carbon:checkmark-filled' : 'carbon:information'" :size="13" />
				<span>{{ tallyText }}</span>
			</span>
			<span class="rb-issues-actions">
				<button
					type="button"
					class="rbc-btn rbc-btn--q rbc-btn--s rb-issues-validate"
					:disabled="!canValidate || validating"
					:aria-busy="validating ? 'true' : 'false'"
					@click="emit('validate')"
				>
					<Icon name="carbon:renew" :size="13" />
					Validate again
				</button>
				<button v-if="closable" type="button" class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-issues-close" aria-label="Close issues" @click="emit('close')">
					<Icon name="carbon:close" :size="14" />
				</button>
			</span>
		</div>
		<!-- Always in the DOM (empty when idle), so a screen reader announces each change of its text. Shown while the
		     server is asked; what the answer left is on screen already (the tally, or the empty state), so it is only read. -->
		<div class="rb-issues-status" :class="{ 'is-read': !validating }" role="status" aria-live="polite">{{ announce }}</div>
		<!-- SB-8D: a Shuffle credential is missing or must be picked: re-read the customer's credentials (outside the rows).
		     Kept once used, so its answer (and the focused button) stays after the re-validation clears the issue. -->
		<div v-if="credentialIssueShown || recheckUsed" class="rb-issues-recheck" @click.capture="recheckUsed = true">
			<ShuffleCredentialRecheck needed />
		</div>

		<!-- RB-31: the last check was for another customer or alert than a launch sends: said, never "nothing left" -->
		<p v-if="checkedElsewhere" class="rbc-al rbc-al--warn rb-issues-elsewhere" role="note" data-test="issues-elsewhere">
			<Icon name="carbon:warning-alt" :size="14" class="rbc-al-icon" />
			<span>{{ checkedElsewhere }}</span>
		</p>

		<div v-if="!issues.length && !checkedElsewhere" class="rb-issues-empty">
			{{ emptyText }}
		</div>
		<div v-else-if="issues.length" class="rb-issues-list">
			<!-- one card per block (the playbook's own first): its name, "Go to block", then each issue under it -->
			<div v-for="g in groups" :key="g.key" class="rbc-card rb-issue-group" :class="`sev-${g.severity}`">
				<div class="rb-issue-group-bar">
					<button v-if="g.nodeId !== null" type="button" class="rb-issue-group-head" @click="emit('select', g.nodeId)">
						<Icon :name="sevIcon(g.severity)" :size="14" />
						<span class="rb-issue-group-name"><Breakable :text="g.name" /></span>
						<span v-if="g.issues.length > 1" class="rbc-cnt rbc-cnt--n rb-issue-group-count">{{ g.issues.length }}</span>
						<span class="rb-issue-goto">Go to block</span>
					</button>
					<div v-else class="rb-issue-group-head is-graph">
						<Icon :name="sevIcon(g.severity)" :size="14" />
						<span class="rb-issue-group-name">Playbook</span>
						<span v-if="g.issues.length > 1" class="rbc-cnt rbc-cnt--n rb-issue-group-count">{{ g.issues.length }}</span>
					</div>
					<button
						type="button"
						class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-issue-group-toggle"
						:aria-expanded="collapsed[g.key] ? 'false' : 'true'"
						:aria-controls="`${baseId}-${groupIndex(g.key)}`"
						:aria-label="collapsed[g.key] ? 'Show these issues' : 'Hide these issues'"
						@click="toggle(g.key)"
					>
						<Icon :name="collapsed[g.key] ? 'carbon:chevron-right' : 'carbon:chevron-down'" :size="13" />
					</button>
				</div>
				<div v-show="!collapsed[g.key]" :id="`${baseId}-${groupIndex(g.key)}`" class="rb-issue-rows">
					<component
						:is="i.nodeId !== null ? 'button' : 'div'"
						v-for="i in g.issues"
						:key="i.key"
						:type="i.nodeId !== null ? 'button' : undefined"
						class="rb-issue-row"
						:class="`sev-${i.severity ?? 'error'}`"
						@click="i.nodeId !== null && emit('select', i.nodeId)"
					>
						<span class="rb-issue-text">
							<span class="rb-issue-name">
								<span class="rb-issue-sev">{{ i.severity === "warning" ? "Warning" : "Error" }}</span>
								{{ visibleText(issueRowText(i)) }}
							</span>
							<span v-if="i.code || i.input || i.inner || i.unplaced || (i.count ?? 1) > 1" class="rb-issue-detail">
								<code v-if="i.code" class="rb-issue-code">{{ visibleText(i.code) }}</code>
								<span v-if="i.input">{{ inputText(i) }}</span>
								<span v-if="i.inner">Inside the sub-playbook block: {{ visibleText(i.inner) }}</span>
								<span v-if="i.unplaced">Block {{ visibleText(i.unplaced) }} (not on the canvas)</span>
								<span v-if="(i.count ?? 1) > 1">×{{ i.count }}</span>
							</span>
						</span>
					</component>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
// D22: the one issues list (the right pane's Playbook tab; the Console look's board A3): D18's client checks and
// the server's validation issues, one card per block in run order. A block's card head ("Go to block") and each
// of its rows select and centre the block; a graph-level row is plain text. Every issue string is untrusted: mustache + visibleText / Breakable,
// never as markup, and nothing is cut (the list scrolls).
import type { BuilderIssue } from "@/types/playbooks.d"
import { computed, onMounted, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"
import ShuffleCredentialRecheck from "./ShuffleCredentialRecheck.vue"
import { CREDENTIAL_ISSUE_CODES } from "./shuffleCredentials"
import { visibleText } from "./untrustedText"
import { groupIssues, issueRowText, issueTally } from "./validationIssues"

const props = withDefaults(
	defineProps<{
		issues: readonly BuilderIssue[]
		/** The run order of block ids; groups follow it. */
		order?: readonly string[]
		validating?: boolean
		/** The last Validate found nothing and the graph has not changed since. */
		checkedClean?: boolean
		/** As checkedClean, but the graph has a sub-playbook block, which the server checks only at launch. */
		checkedPartial?: boolean
		canValidate?: boolean
		/** RB-31: the last check was for another customer or alert than a launch sends (the sentence), else null. */
		checkedElsewhere?: string | null
		/** Whether the panel can be closed (a popover); false when it sits in the Playbook tab. */
		closable?: boolean
	}>(),
	{ order: () => [], validating: false, checkedClean: false, checkedPartial: false, canValidate: true, checkedElsewhere: null, closable: true }
)

const emit = defineEmits<{
	(e: "select", nodeId: string): void
	(e: "validate"): void
	(e: "close"): void
}>()

const baseId = useId() ?? "rb-issues"
const collapsed = ref<Record<string, boolean>>({})

const groups = computed(() => groupIssues(props.issues, props.order))
/** SB-8D: one of the listed issues says a Shuffle credential is needed, none is saved, or one must be picked. */
const credentialIssueShown = computed(() => props.issues.some(i => CREDENTIAL_ISSUE_CODES.has(i.code ?? "")))
/** The re-check was used here: the control stays for the panel's life, with what it said. */
const recheckUsed = ref(false)
const tally = computed(() => issueTally(props.issues))
const tallyText = computed(() => {
	const { errors, warnings } = tally.value
	if (!errors && !warnings) return props.checkedClean ? "No issues" : "Nothing listed"
	const parts: string[] = []
	if (errors) parts.push(`${errors} error${errors === 1 ? "" : "s"}`)
	if (warnings) parts.push(`${warnings} warning${warnings === 1 ? "" : "s"}`)
	return parts.join(" · ")
})
const emptyText = computed(() => {
	if (props.checkedClean) return "No issues found"
	if (props.checkedPartial) return "No issues in this graph; sub-playbooks are checked at launch."
	return "Nothing left from the last check. Validate again to confirm."
})

// The live region's text: "Checking" while the server answers, then what the answer left (the tally, or
// the empty state). Set after mount, so the region is in the DOM before its first text arrives.
const CHECKING = "Checking the playbook with the server"
const announce = ref("")
function resultText(): string {
	if (props.issues.length) return tallyText.value
	return props.checkedElsewhere || emptyText.value
}
watch(
	() => props.validating,
	(now, was) => {
		if (now) announce.value = CHECKING
		else if (was) announce.value = resultText()
	}
)
onMounted(() => {
	if (props.validating) announce.value = CHECKING
})

function groupIndex(key: string): number {
	return groups.value.findIndex(g => g.key === key)
}
function toggle(key: string) {
	collapsed.value = { ...collapsed.value, [key]: !collapsed.value[key] }
}
function sevIcon(sev: string | undefined): string {
	return sev === "warning" ? "carbon:warning-alt" : "carbon:warning-alt-filled"
}
function inputText(i: BuilderIssue): string {
	const name = visibleText(i.input ?? "")
	return i.inputLabel ? `Input: ${visibleText(i.inputLabel)} (${name})` : `Input: ${name}`
}
</script>

<style scoped lang="scss">
.rb-issues-panel {
	display: flex;
	flex-direction: column;
	gap: 12px;
	min-width: 0;
	position: relative;
	color: var(--rb-fg);
	font-size: 13px;
	line-height: 1.35;
}
/* as a floating panel (closable) it keeps a width of its own and its list scrolls inside */
.rb-issues-panel--float {
	min-width: 260px;
	max-width: 420px;
	.rb-issues-list {
		max-height: min(60vh, 480px); /* rb-cap: the list scrolls, nothing is cut */
		overflow-y: auto;
	}
}
.rb-issues-head {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 4px 8px;
	min-height: 22px;
}
.rb-issues-tally {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	font-size: 11px;
	font-weight: 600;
	overflow-wrap: anywhere;
	&.sev-error {
		color: var(--rb-ink-error);
	}
	&.sev-warning {
		color: var(--rb-ink-warning);
	}
	&.sev-clean {
		color: var(--rb-ink-success);
	}
	&.sev-neutral {
		color: var(--rb-fg-2);
	}
}
.rb-issues-actions {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	margin-left: auto;
}
.rb-issues-recheck {
	min-width: 0;
}
/* idle, or saying what the panel already shows, the live region stays in the DOM but takes no room */
.rb-issues-status.is-read {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	overflow: hidden; /* rb-clip: read aloud only: the tally and the empty state show the same words */
	clip-path: inset(50%);
}
.rb-issues-elsewhere {
	margin: 0;
	font-size: 12px;
	color: var(--rb-fg);
	overflow-wrap: anywhere;
	min-width: 0;
	span {
		min-width: 0;
		flex: 1 1 auto;
	}
}
.rb-issues-status,
.rb-issues-empty {
	font-size: 12px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-issues-list {
	display: flex;
	flex-direction: column;
	gap: 12px;
	min-width: 0;
}
.rb-issue-group {
	display: flex;
	flex-direction: column;
	gap: 4px;
	min-width: 0;
	padding: 9px 10px;
}
.rb-issue-group-bar {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
}
/* the card's head: the block's name, then "Go to block" at its end (the whole row is the control) */
.rb-issue-group-head {
	flex: 1;
	min-width: 0;
	display: flex;
	align-items: flex-start;
	flex-wrap: wrap;
	gap: 2px 8px;
	padding: 0;
	border: none;
	border-radius: 2px;
	background: transparent;
	color: var(--rb-fg);
	text-align: left;
	font: 600 13px/1.35 var(--font-family);
	cursor: pointer;
	> :first-child {
		flex: none;
		margin-top: 2px;
	}
	&.is-graph {
		cursor: default;
	}
	&:hover:not(.is-graph) .rb-issue-goto {
		text-decoration: underline;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
.rb-issue-group.sev-error .rb-issue-group-head > :first-child {
	color: var(--rb-ink-error);
}
.rb-issue-group.sev-warning .rb-issue-group-head > :first-child {
	color: var(--rb-ink-warning);
}
.rb-issue-group-name {
	flex: 1 1 6em;
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-issue-group-count {
	margin-top: 1px;
}
.rb-issue-goto {
	flex: none;
	font-size: 12px;
	font-weight: 500;
	color: var(--rb-ink-primary);
}
.rb-issue-group-toggle {
	flex: none;
	margin: -1px -4px 0 0;
}
.rb-issue-rows {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
}
.rb-issue-row {
	display: block;
	width: 100%;
	min-width: 0;
	padding: 0;
	text-align: left;
	border: none;
	border-radius: 2px;
	background: transparent;
	color: var(--rb-fg-2);
	font: inherit;
}
button.rb-issue-row {
	cursor: pointer;
	&:hover .rb-issue-name {
		color: var(--rb-fg);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
.rb-issue-text {
	display: flex;
	flex-direction: column;
	gap: 2px;
	min-width: 0;
}
.rb-issue-name {
	font-size: 12px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
/* the severity in a word, never colour alone */
.rb-issue-sev {
	margin-right: 4px;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-ink-error);
}
.rb-issue-row.sev-warning .rb-issue-sev {
	color: var(--rb-ink-warning);
}
.rb-issue-detail {
	display: flex;
	flex-wrap: wrap;
	gap: 2px 8px;
	font-size: 11px;
	line-height: 1.4;
	color: var(--rb-fg-3);
	overflow-wrap: anywhere;
}
.rb-issue-code {
	padding: 0;
	background: none;
	font-family: var(--rb-mono);
	font-size: 11px;
	overflow-wrap: anywhere;
}
</style>
