<template>
	<div class="rb-pbtab">
		<div class="rbc-pb rb-pbtab-body">
			<PlaybookSettings />

			<div class="rbc-sep" />
			<section class="rb-pbtab-section" aria-label="Issues">
				<IssuesPanel
					:issues
					:order="runOrderIds"
					:validating
					:checked-clean="issueCheckedClean"
					:checked-partial="issueCheckPartial"
					:checked-elsewhere="issueCheckedElsewhere"
					:can-validate="nodes.length > 0"
					:closable="false"
					class="rb-pbtab-issues"
					@select="selectIssueBlock"
					@validate="validateNow"
				/>
			</section>

			<div class="rbc-sep" />
			<section class="rbc-fld rb-pbtab-section" aria-label="What a run touches">
				<h3 class="rbc-lb rb-pbtab-title">What a run touches</h3>
				<!-- the counts as figures (blocks, writes, approvals), then what else a run does, in words -->
				<div v-if="stats.length" class="rb-pbtab-stats">
					<div v-for="c in stats" :key="c.key" class="rbc-stat rb-pbtab-chip" :class="[`tone-${c.tone}`, { 'rb-pbtab-stat--approval': c.key === 'change' }]">
						<b>{{ c.figure }}</b> <span>{{ c.unit }}</span>
					</div>
				</div>
				<div v-if="notes.length" class="rb-pbtab-chips">
					<span v-for="c in notes" :key="c.key" class="rbc-tag rb-pbtab-chip" :class="[`tone-${c.tone}`, toneTag(c.tone)]">
						<Icon :name="c.icon" :size="12" />
						<span>{{ c.text }}</span>
					</span>
				</div>
				<p v-if="!chips.length" class="rb-pbtab-none">Add some blocks to see what this playbook will do.</p>
			</section>
		</div>

		<div class="rbc-pf rb-pbtab-foot">
			<button type="button" class="rbc-btn rbc-btn--ter" :disabled="!nodes.length" data-test="pb-save-as" @click="openSaveAs">Save as copy</button>
			<button type="button" class="rbc-btn rbc-btn--ter" :disabled="!nodes.length" data-test="pb-export" @click="exportJson">
				<Icon name="carbon:download" :size="15" />
				Export JSON
			</button>
			<span class="rbc-x" />
			<button
				type="button"
				class="rbc-btn rbc-btn--err rb-pbtab-clear"
				:disabled="!nodes.length"
				title="Clear playbook"
				aria-label="Clear playbook"
				data-test="pb-clear"
				@click="clearAll"
			>
				Clear
			</button>
		</div>
	</div>
</template>

<script setup lang="ts">
// The right pane's Playbook tab in Build mode: everything about the playbook as a whole, once. Its settings
// (PlaybookSettings: name, description, tags, scope and the read-only facts), its issues with Validate
// (IssuesPanel; the top bar's chip only counts them and opens this tab), what a run of it touches, and the
// commands on the whole playbook: Save as copy, Export JSON and Clear. Save itself stays in the top bar.
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import IssuesPanel from "./IssuesPanel.vue"
import PlaybookSettings from "./PlaybookSettings.vue"

const {
	nodes,
	chips,
	issues,
	runOrderIds,
	validating,
	validateNow,
	selectIssueBlock,
	issueCheckedClean,
	issueCheckPartial,
	issueCheckedElsewhere,
	openSaveAs,
	exportJson,
	clearAll
} = useBuilderContext()

// What a run touches: a chip that starts with a count ("11 blocks", "1 needs approval") is a figure with its unit;
// the others (a close of the alert, where indicators go, a sub-playbook's uncounted blocks) stay sentences.
const FIGURE = /^(\d[\d.,]*) (\S.*)$/
const stats = computed(() =>
	chips.value.flatMap(c => {
		const m = FIGURE.exec(c.text)
		return m ? [{ key: c.key, tone: c.tone, figure: m[1].trim(), unit: m[2] }] : []
	})
)
const notes = computed(() => chips.value.filter(c => !FIGURE.test(c.text)))
const TONE_TAG: Readonly<Record<string, string>> = { primary: "rbc-tag--pri", warning: "rbc-tag--warn", error: "rbc-tag--err", success: "rbc-tag--ok", info: "rbc-tag--info" }
function toneTag(tone: string): string {
	return Object.hasOwn(TONE_TAG, tone) ? TONE_TAG[tone] : ""
}
</script>

<style scoped lang="scss">
.rb-pbtab { display: flex; flex-direction: column; height: 100%; min-height: 0; min-width: 0; color: var(--rb-fg); font-size: 13px; line-height: 1.35; }
/* (the root class in front: these outrank console.scss's .rbc-pb, which sets a 14px gap) */
.rb-pbtab .rb-pbtab-body { flex: 1 1 0; gap: 12px; overflow-y: auto; scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent; }
.rb-pbtab-section { min-width: 0; }
.rb-pbtab-title { margin: 0; font-family: var(--font-family); }
/* the issues list fills the tab's width */
.rb-pbtab-issues { min-width: 0; max-width: none; width: 100%; }
/* the figures: three to a row where they fit, each with its unit under it */
.rb-pbtab-stats { display: flex; flex-wrap: wrap; gap: 8px; min-width: 0; }
.rb-pbtab-stats .rbc-stat {
	flex: 1 1 84px;
	overflow-wrap: anywhere;
	&.tone-primary b { color: var(--rb-ink-primary); }
	&.tone-warning b,
	&.rb-pbtab-stat--approval b { color: var(--rb-ink-warning); }
}
.rb-pbtab-chips { display: flex; flex-wrap: wrap; gap: 6px; min-width: 0; }
.rb-pbtab-chips .rb-pbtab-chip { flex: 0 1 auto; min-width: 0; align-items: flex-start; overflow-wrap: anywhere; }
.rb-pbtab-none { margin: 0; font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); }
</style>
