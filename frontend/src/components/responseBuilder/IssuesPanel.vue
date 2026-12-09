<template>
	<div class="rb-issues-panel rb-scope" role="region" aria-label="Playbook issues">
		<div class="rb-issues-head">
			<span class="rb-issues-tally" :class="issues.length ? (tally.errors ? 'sev-error' : 'sev-warning') : checkedClean ? 'sev-clean' : 'sev-neutral'">
				<Icon :name="issues.length ? 'carbon:warning-alt-filled' : checkedClean ? 'carbon:checkmark-filled' : 'carbon:information'" :size="13" />
				<span>{{ tallyText }}</span>
			</span>
			<span class="rb-issues-actions">
				<button type="button" class="rb-issues-validate" :disabled="!canValidate || validating" :aria-busy="validating ? 'true' : 'false'" @click="emit('validate')">
					<Icon name="carbon:checkmark" :size="13" />
					Validate
				</button>
				<button type="button" class="rb-issues-close" aria-label="Close issues" @click="emit('close')">
					<Icon name="carbon:close" :size="14" />
				</button>
			</span>
		</div>
		<!-- Always in the DOM (empty when idle), so a screen reader announces each change of its text. -->
		<div class="rb-issues-status" role="status" aria-live="polite">{{ announce }}</div>
		<!-- SB-8D: a Shuffle credential is missing or must be picked: re-read the customer's credentials (outside the rows).
		     Kept once used, so its answer (and the focused button) stays after the re-validation clears the issue. -->
		<div v-if="credentialIssueShown || recheckUsed" class="rb-issues-recheck" @click.capture="recheckUsed = true">
			<ShuffleCredentialRecheck needed />
		</div>

		<!-- RB-31: the last check was for another customer or alert than a launch sends: said, never "nothing left" -->
		<p v-if="checkedElsewhere" class="rb-issues-elsewhere" role="note" data-test="issues-elsewhere">
			<Icon name="carbon:warning-alt" :size="13" />
			<span>{{ checkedElsewhere }}</span>
		</p>

		<div v-if="!issues.length && !checkedElsewhere" class="rb-issues-empty">
			{{ emptyText }}
		</div>
		<div v-else-if="issues.length" class="rb-issues-list">
			<div v-for="g in groups" :key="g.key" class="rb-issue-group" :class="`sev-${g.severity}`">
				<div class="rb-issue-group-bar">
					<button v-if="g.nodeId !== null" type="button" class="rb-issue-group-head" @click="emit('select', g.nodeId)">
						<Icon :name="sevIcon(g.severity)" :size="13" />
						<span class="rb-issue-group-name"><Breakable :text="g.name" mono /></span>
						<span class="rb-issue-group-count">{{ g.issues.length }}</span>
					</button>
					<div v-else class="rb-issue-group-head is-graph">
						<Icon :name="sevIcon(g.severity)" :size="13" />
						<span class="rb-issue-group-name">Playbook</span>
						<span class="rb-issue-group-count">{{ g.issues.length }}</span>
					</div>
					<button
						type="button"
						class="rb-issue-group-toggle"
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
						<Icon :name="sevIcon(i.severity)" :size="12" />
						<span class="rb-issue-text">
							<span class="rb-issue-name">
								<span class="rb-issue-sev">{{ i.severity === "warning" ? "Warning" : "Error" }}</span>
								{{ visibleText(issueRowText(i)) }}
							</span>
							<span class="rb-issue-detail">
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
// D22: the one issues panel (inside D18's Issues chip popover): D18's client checks and the server's
// validation issues, grouped by block in run order. A block row (and its group head) selects and centres the
// block; a graph-level row is plain text. Every issue string is untrusted: mustache + visibleText / Breakable,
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
	}>(),
	{ order: () => [], validating: false, checkedClean: false, checkedPartial: false, canValidate: true, checkedElsewhere: null }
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
	gap: 6px;
	min-width: 260px;
	max-width: 420px;
	color: var(--rb-fg);
}
.rb-issues-head {
	display: flex;
	align-items: center;
	justify-content: space-between;
	flex-wrap: wrap;
	gap: 8px;
}
.rb-issues-tally {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	font-size: 12px;
	font-weight: 600;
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
}
.rb-issues-validate,
.rb-issues-close {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 2px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	&:hover:not(:disabled) {
		border-color: var(--primary-color);
	}
	&:disabled {
		opacity: 0.55;
		cursor: default;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-issues-close {
	padding: 2px 4px;
	border-color: transparent;
	background: transparent;
}
/* idle (empty), the live region stays in the DOM but takes no room */
.rb-issues-recheck {
	padding: 0 12px;
	min-width: 0;
}
.rb-issues-status:empty {
	position: absolute;
	width: 1px;
	height: 1px;
}
.rb-issues-elsewhere {
	display: flex;
	align-items: flex-start;
	gap: 6px;
	margin: 0;
	padding: 6px 9px;
	border: 1px solid color-mix(in srgb, var(--warning-color) 45%, transparent);
	border-radius: 7px;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-ink-warning);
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
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-issues-list {
	display: flex;
	flex-direction: column;
	gap: 6px;
	max-height: min(60vh, 480px); /* rb-cap: the list scrolls, nothing is cut */
	overflow-y: auto;
}
.rb-issue-group-bar {
	display: flex;
	align-items: flex-start;
	gap: 2px;
}
.rb-issue-group-head {
	flex: 1;
	min-width: 0;
	display: flex;
	align-items: flex-start;
	gap: 6px;
	padding: 4px 6px;
	border: none;
	border-radius: 6px;
	background: transparent;
	color: var(--rb-fg);
	text-align: left;
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	&.is-graph {
		cursor: default;
	}
	&:hover:not(.is-graph) {
		background: var(--rb-hover);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-issue-group.sev-error .rb-issue-group-head > :first-child {
	color: var(--rb-ink-error);
}
.rb-issue-group.sev-warning .rb-issue-group-head > :first-child {
	color: var(--rb-ink-warning);
}
.rb-issue-group-name {
	flex: 1;
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-issue-group-count {
	flex-shrink: 0;
	font-size: 11px;
	color: var(--rb-fg-2);
}
.rb-issue-group-toggle {
	display: inline-flex;
	align-items: center;
	padding: 4px;
	border: none;
	border-radius: 6px;
	background: transparent;
	color: var(--rb-fg-2);
	cursor: pointer;
	&:hover {
		background: var(--rb-hover);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-issue-rows {
	display: flex;
	flex-direction: column;
	gap: 2px;
	padding-left: 12px;
}
.rb-issue-row {
	display: flex;
	align-items: flex-start;
	gap: 6px;
	width: 100%;
	padding: 6px 8px;
	text-align: left;
	border: none;
	border-radius: 6px;
	background: transparent;
	color: var(--rb-ink-error);
	font-family: var(--font-family);
	&.sev-warning {
		color: var(--rb-ink-warning);
	}
}
button.rb-issue-row {
	cursor: pointer;
	&:hover {
		background: var(--rb-hover);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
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
	font-weight: 600;
	color: var(--rb-fg);
	overflow-wrap: anywhere;
}
.rb-issue-sev {
	margin-right: 4px;
	font-size: 11px;
	font-weight: 700;
	text-transform: uppercase;
	letter-spacing: 0.03em;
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
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-issue-code {
	font-family: var(--rb-mono);
	font-size: 11px;
	overflow-wrap: anywhere;
}
</style>
