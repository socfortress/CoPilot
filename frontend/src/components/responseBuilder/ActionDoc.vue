<template>
	<article ref="rootRef" class="rb-doc" :aria-labelledby="`${uid}-title`">
		<div v-if="showBack" class="rb-doc-backrow">
			<button ref="backRef" type="button" class="rbc-btn rbc-btn--q rbc-btn--s rb-doc-back" @click="emit('back')">
				<Icon name="carbon:arrow-left" :size="13" />
				Back
			</button>
		</div>

		<!-- the action: its category tile, its name, where it lives and what it does, and its star -->
		<div class="rbc-ph rb-doc-head">
			<span class="rbc-tile rbc-tile--lg rb-doc-tile" :class="`rbc-cat-${entry.category}`"><Icon :name="headIcon" :size="18" /></span>
			<div class="rbc-x">
				<h2 :id="`${uid}-title`" ref="titleRef" class="rbc-ph-name rb-doc-title" tabindex="-1">{{ visibleText(entry.displayName) }}</h2>
				<div class="rbc-ph-sub rb-doc-sub">
					<nav class="rb-doc-crumbs" aria-label="Breadcrumb">
						<template v-for="(c, i) in crumbs" :key="i">
							<span v-if="i" class="rb-doc-sep" aria-hidden="true">›</span>
							<span class="rb-doc-crumb">{{ visibleText(c) }}</span>
						</template>
					</nav>
					<span class="rb-doc-sep" aria-hidden="true">·</span>
					<span class="rb-doc-riskword">{{ doc.risk.word }}</span>
				</div>
			</div>
			<button
				type="button"
				class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-doc-star"
				:class="{ on: favourite }"
				:aria-pressed="favourite ? 'true' : 'false'"
				:aria-label="favourite ? `Unstar ${visibleText(entry.displayName)}` : `Star ${visibleText(entry.displayName)}`"
				@click="emit('star', entry.key)"
			>
				<Icon :name="favourite ? 'carbon:star-filled' : 'carbon:star'" :size="15" />
			</button>
		</div>

		<div class="rb-doc-body">
			<!-- the board's order: what it does, what it needs, what it gives back, then its facts. A block that changes or
			     sends something says so before all of it (DE-10); one that only reads says it with its facts, below -->
			<div v-if="!onlyReads" class="rbc-al rb-doc-callout" :class="`tone-${doc.risk.tone}`" role="note">
				<Icon :name="doc.risk.icon" :size="16" class="rbc-al-icon" />
				<div>
					<strong>{{ doc.risk.word }}.</strong>
					{{ doc.risk.sentence }}
				</div>
			</div>

			<div v-if="doc.hiddenChars" class="rbc-al rb-doc-callout tone-warning" role="note">
				<Icon name="carbon:warning-alt-filled" :size="16" class="rbc-al-icon" />
				<div>{{ HIDDEN_CHARS_WARNING }}</div>
			</div>

			<section class="rb-doc-section" :aria-labelledby="`${uid}-desc`">
				<h3 :id="`${uid}-desc`" class="rb-doc-sr">Description</h3>
				<p class="rb-doc-desc" :class="{ muted: doc.descriptionEmpty }">{{ visibleText(doc.description) }}</p>
			</section>

			<!-- what the block is marked with, in words -->
			<div class="rb-doc-badges">
				<span v-for="b in badges" :key="b.key" class="rbc-tag rb-doc-badge" :class="`tone-${b.tone}`">
					<Icon :name="b.icon" :size="11" />
					{{ b.word }}
				</span>
				<span class="rbc-tag rb-doc-badge tone-muted">
					<Icon :name="entry.os === 'Any' ? 'carbon:function' : osIcon" :size="11" />
					{{ entry.os === "Any" ? "Any OS" : entry.os }}
				</span>
			</div>

			<!-- SH4: Shuffle refusing this customer's runs -->
			<ShuffleRunsBlocked v-if="app?.warning" :text="app.warning" />
			<!-- SH8: the app needs a credential the customer's Shuffle has none of: added in Shuffle, never here -->
			<ShuffleCredentialSetup v-if="credentialNeeded" :app-name="entry.meta.shuffle?.appName ?? ''" :url="entry.meta.shuffle?.credentialSetupUrl" />
			<!-- SB-8D: re-read the customer's Shuffle credentials (beside the setup notice, never inside it: the answer outlives it) -->
			<ShuffleCredentialRecheck v-if="isShuffleEntry" :needed="credentialNeeded" :app-id="entry.meta.shuffle?.appId ?? null" />

			<!-- SH4: a Shuffle workflow's steps, each with its app, action and risk -->
			<section v-if="workflowSteps.length" class="rb-doc-section" :aria-labelledby="`${uid}-steps`">
				<h3 :id="`${uid}-steps`">
					Workflow steps
					<span class="rb-doc-count">· {{ stepsCountText(workflowSteps.length, workflowTotal) }}</span>
				</h3>
				<ShuffleWorkflowSteps :steps="workflowSteps" :total="workflowTotal" />
			</section>

			<!-- SBD-4: "Risk not checked" (the badge above) says what it means and what to do, here where the block is read -->
			<p v-if="riskUnchecked" class="rb-doc-note warn" data-test="doc-risk-unchecked">
				<Icon name="carbon:warning-alt" :size="12" />
				<span>{{ RISK_UNCHECKED_TAG }}: {{ RISK_UNCHECKED_RUN_HINT }}</span>
			</p>

			<!-- SB-15: why a Shuffle workflow needs approval (a User Input trigger, …), each line the server's text -->
			<section v-if="riskReasons.length" class="rb-doc-section" :aria-labelledby="`${uid}-risk`" data-test="doc-risk-reasons">
				<h3 :id="`${uid}-risk`">{{ RISK_REASONS_HEAD }}</h3>
				<ShuffleRiskReasons :reasons="riskReasons" headless />
			</section>

			<!-- SBD-4: which of CoPilot's argument keys a Shuffle workflow's steps send to an address, recipient, URL or header -->
			<section v-if="destKeys.length || wholeArgument" class="rb-doc-section" :aria-labelledby="`${uid}-dest`" data-test="doc-dest-keys">
				<h3 :id="`${uid}-dest`">{{ DEST_KEYS_LABEL }}</h3>
				<ShuffleDestKeys :keys="destKeys" :whole="wholeArgument" headless />
			</section>

			<section class="rb-doc-section" :aria-labelledby="`${uid}-inputs`">
				<h3 :id="`${uid}-inputs`">
					Needs
					<span class="rb-doc-count">· {{ doc.inputs.length.toLocaleString() }}</span>
				</h3>
				<p v-if="!doc.inputs.length" class="rb-doc-note">This block takes no inputs</p>
				<table v-else class="rb-doc-table" role="table">
					<caption class="rb-doc-caption">Inputs of {{ visibleText(entry.displayName) }}</caption>
					<thead role="rowgroup">
						<tr role="row">
							<th v-for="c in INPUT_COLUMNS" :key="c" role="columnheader" scope="col">{{ c }}</th>
						</tr>
					</thead>
					<tbody role="rowgroup">
						<tr v-for="inp in doc.inputs" :key="inp.name" role="row" class="rb-doc-input">
							<td role="cell">
								<span class="rb-doc-cell-label">{{ INPUT_COLUMNS[0] }}</span>
								<span class="rb-doc-cell-main">{{ visibleText(inp.label) }}</span>
								<span class="rb-doc-cell-sub"><Breakable :text="inp.name" mono /></span>
							</td>
							<td role="cell">
								<span class="rb-doc-cell-label">{{ INPUT_COLUMNS[1] }}</span>
								<span :class="{ 'rb-doc-req': inp.required === 'Required' }">{{ inp.required }}</span>
							</td>
							<td role="cell">
								<span class="rb-doc-cell-label">{{ INPUT_COLUMNS[2] }}</span>
								<span class="rb-doc-prose">{{ inp.kind }}</span>
							</td>
							<td role="cell">
								<span class="rb-doc-cell-label">{{ INPUT_COLUMNS[3] }}</span>
								<span class="rb-doc-prose">{{ visibleText(inp.accepts) }}</span>
							</td>
							<td role="cell" :class="{ 'rb-doc-cell-none': !inp.help && !inp.startsAs && !inp.refusesUntrusted }">
								<span class="rb-doc-cell-label">{{ INPUT_COLUMNS[4] }}</span>
								<span v-if="inp.help" class="rb-doc-prose">{{ visibleText(inp.help) }}</span>
								<span v-if="inp.startsAs" class="rb-doc-cell-sub">
									Starts as
									<Breakable :text="inp.startsAs" mono />
								</span>
								<span v-if="inp.refusesUntrusted" class="rbc-tag rb-doc-badge tone-warning rb-doc-refuses">
									<Icon name="carbon:locked" :size="11" />
									Refuses untrusted data
								</span>
								<span v-if="!inp.help && !inp.startsAs && !inp.refusesUntrusted" class="rb-doc-muted">—</span>
							</td>
						</tr>
					</tbody>
				</table>
			</section>

			<section v-if="doc.params" class="rb-doc-section" :aria-labelledby="`${uid}-params`">
				<h3 :id="`${uid}-params`">
					Parameters
					<span class="rb-doc-count">· {{ doc.params.rows.length.toLocaleString() }}</span>
				</h3>
				<p v-if="doc.params.empty" class="rb-doc-note">{{ doc.params.empty }}</p>
				<p v-if="doc.params.degraded" class="rb-doc-note warn">
					<Icon name="carbon:warning-alt" :size="12" />
					<span>{{ visibleText(doc.params.degraded) }}</span>
				</p>
				<table v-if="doc.params.rows.length" class="rb-doc-table" role="table">
					<caption class="rb-doc-caption">Parameters of {{ visibleText(entry.displayName) }}</caption>
					<thead role="rowgroup">
						<tr role="row">
							<th v-for="c in PARAM_COLUMNS" :key="c" role="columnheader" scope="col">{{ c }}</th>
						</tr>
					</thead>
					<tbody role="rowgroup">
						<tr v-for="(p, i) in doc.params.rows" :key="i" role="row" class="rb-doc-param">
							<td role="cell">
								<span class="rb-doc-cell-label">{{ PARAM_COLUMNS[0] }}</span>
								<span class="rb-doc-cell-main">{{ visibleText(p.label) }}</span>
								<span v-if="p.name" class="rb-doc-cell-sub"><Breakable :text="p.name" mono /></span>
							</td>
							<td role="cell">
								<span class="rb-doc-cell-label">{{ PARAM_COLUMNS[1] }}</span>
								<span :class="{ 'rb-doc-req': p.required === 'Required' }">{{ p.required }}</span>
							</td>
							<td role="cell" :class="{ 'rb-doc-cell-none': p.type === NONE && !p.enumValues.length }">
								<span class="rb-doc-cell-label">{{ PARAM_COLUMNS[2] }}</span>
								<span>{{ visibleText(p.type) }}</span>
								<span v-if="p.enumValues.length" class="rb-doc-cell-sub">One of: {{ visibleText(p.enumValues.join(", ")) }}</span>
							</td>
							<td role="cell" :class="{ 'rb-doc-param-nodefault': p.default === NONE }">
								<span class="rb-doc-cell-label">{{ PARAM_COLUMNS[3] }}</span>
								<Breakable :text="p.default" mono />
							</td>
							<td role="cell" :class="{ 'rb-doc-cell-none': p.description === NONE }">
								<span class="rb-doc-cell-label">{{ PARAM_COLUMNS[4] }}</span>
								<span class="rb-doc-prose">{{ visibleText(p.description) }}</span>
							</td>
						</tr>
					</tbody>
				</table>
			</section>

			<section class="rb-doc-section" :aria-labelledby="`${uid}-outputs`">
				<h3 :id="`${uid}-outputs`">
					Gives back
					<span class="rb-doc-count">· {{ doc.outputs.rows.length.toLocaleString() }}</span>
				</h3>
				<p v-if="doc.outputs.empty" class="rb-doc-note">{{ doc.outputs.empty }}</p>
				<template v-else>
					<p class="rb-doc-note">{{ doc.outputs.bindHint }}</p>
					<table class="rb-doc-table" role="table">
						<caption class="rb-doc-caption">Output datapaths of {{ visibleText(entry.displayName) }}</caption>
						<thead role="rowgroup">
							<tr role="row">
								<th v-for="c in OUTPUT_COLUMNS" :key="c" role="columnheader" scope="col">{{ c }}</th>
							</tr>
						</thead>
						<tbody role="rowgroup">
							<tr v-for="o in doc.outputs.rows" :key="o.key" role="row" class="rb-doc-output" :class="{ child: o.child }">
								<td role="cell">
									<span class="rb-doc-cell-label">{{ OUTPUT_COLUMNS[0] }}</span>
									<span class="rb-doc-path">
										<Breakable :text="o.display" mono />
										<button
											type="button"
											class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-doc-icon-btn"
											:aria-label="`Copy ${visibleText(o.copyText)}`"
											@click="copyDatapath(o.copyText)"
										>
											<Icon name="carbon:copy" :size="12" />
										</button>
									</span>
								</td>
								<td role="cell">
									<span class="rb-doc-cell-label">{{ OUTPUT_COLUMNS[1] }}</span>
									<span>{{ o.typeWord }}</span>
									<span v-if="o.optional" class="rbc-tag rb-doc-badge tone-muted rb-doc-optional">Optional</span>
								</td>
								<td role="cell" :class="{ 'rb-doc-cell-none': !o.containsWords }">
									<span class="rb-doc-cell-label">{{ OUTPUT_COLUMNS[2] }}</span>
									<span class="rb-doc-prose">{{ o.containsWords || "—" }}</span>
								</td>
								<td role="cell" :class="{ 'rb-doc-cell-none': !o.description }">
									<span class="rb-doc-cell-label">{{ OUTPUT_COLUMNS[3] }}</span>
									<span class="rb-doc-prose">{{ visibleText(o.description) || "—" }}</span>
								</td>
							</tr>
						</tbody>
					</table>
				</template>
			</section>

			<!-- who it runs as, whether it can run here, and what really runs -->
			<dl class="rb-doc-facts">
				<template v-for="f in doc.facts" :key="f.label">
					<dt>{{ f.label }}</dt>
					<dd>{{ visibleText(f.value) }}</dd>
				</template>
			</dl>

			<div class="rb-doc-ident">
				<span class="rb-doc-ident-label">{{ doc.identifierLabel }}</span>
				<code class="rb-doc-ident-value"><Breakable :text="entry.identifier" mono /></code>
			</div>

			<div v-if="onlyReads" class="rbc-al rb-doc-callout" :class="`tone-${doc.risk.tone}`" role="note">
				<Icon :name="doc.risk.icon" :size="16" class="rbc-al-icon" />
				<div>
					<strong>{{ doc.risk.word }}.</strong>
					{{ doc.risk.sentence }}
				</div>
			</div>

			<section class="rb-doc-section" :aria-labelledby="`${uid}-safety`">
				<h3 :id="`${uid}-safety`">Data safety</h3>
				<div class="rbc-al rb-doc-callout" :class="`tone-${doc.safety.tone}`">
					<Icon :name="doc.safety.icon" :size="16" class="rbc-al-icon" />
					<div>
						<strong>{{ doc.safety.word }}.</strong>
						{{ doc.safety.text }}
					</div>
				</div>
				<p v-if="doc.safety.refusing.length" class="rb-doc-note">
					Refuses untrusted data in: {{ visibleText(doc.safety.refusing.join(", ")) }}.
				</p>
				<p v-if="doc.safety.extra" class="rb-doc-note">{{ doc.safety.extra }}</p>
			</section>

			<!-- SB-5: how to use a Shuffle datastore block: its rules, then three recipes, every line whole -->
			<section v-if="doc.datastore" class="rb-doc-section" :aria-labelledby="`${uid}-datastore`" data-test="doc-datastore">
				<h3 :id="`${uid}-datastore`">Using the Shuffle datastore</h3>
				<ul class="rb-doc-ds-points">
					<li v-for="(p, i) in doc.datastore.points" :key="i">{{ p }}</li>
				</ul>
				<div v-for="r in doc.datastore.recipes" :key="r.title" class="rb-doc-ds-recipe">
					<h4>{{ r.title }}</h4>
					<ol>
						<li v-for="(step, i) in r.steps" :key="i">{{ step }}</li>
					</ol>
				</div>
			</section>

			<section v-if="doc.script" class="rb-doc-section" :aria-labelledby="`${uid}-script`">
				<h3 :id="`${uid}-script`">Script</h3>
				<dl class="rb-doc-facts">
					<template v-if="doc.script.name">
						<dt>Script</dt>
						<dd><Breakable :text="doc.script.name" mono /></dd>
					</template>
					<template v-if="doc.script.version">
						<dt>Version</dt>
						<dd>{{ visibleText(doc.script.version) }}</dd>
					</template>
					<template v-if="doc.script.lastUpdated">
						<dt>Last updated</dt>
						<dd>{{ visibleText(doc.script.lastUpdated) }}</dd>
					</template>
					<template v-if="doc.script.url">
						<dt>Source</dt>
						<dd>
							<a v-if="doc.script.href" class="rb-doc-link" :href="doc.script.href" target="_blank" rel="noopener noreferrer">
								<Breakable :text="doc.script.href" mono />
								<Icon name="carbon:launch" :size="12" />
							</a>
							<Breakable v-else :text="doc.script.url" mono />
						</dd>
					</template>
				</dl>
			</section>
		</div>

		<!-- the footer stays in view: copy what runs, and add the block (after the selected one, or as a new one) -->
		<div class="rb-doc-bar">
			<p v-if="!entry.available" class="rb-doc-note warn">
				<Icon name="carbon:warning-alt" :size="12" />
				<span>Not available: {{ visibleText(entry.unavailableReason) }}</span>
			</p>
			<p class="rb-doc-status" role="status" aria-live="polite">{{ status }}</p>
			<div class="rb-doc-bar-buttons">
				<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s rb-doc-btn" @click="copyIdentifier">
					<Icon name="carbon:copy" :size="13" />
					Copy identifier
				</button>
				<button v-if="addAfterLabel" type="button" class="rbc-btn rb-doc-btn" :disabled="!entry.available" @click="emit('add-after', entry)">
					<Icon name="carbon:flow" :size="14" />
					Add after {{ visibleText(addAfterLabel) }}
				</button>
				<button type="button" class="rbc-btn rbc-btn--pri rb-doc-btn primary" :disabled="!entry.available" @click="emit('add', entry)">
					<Icon name="carbon:add" :size="15" />
					{{ addAfterLabel ? "Add as a new block" : "Add to playbook" }}
				</button>
			</div>
		</div>
	</article>
</template>

<script setup lang="ts">
// An action's documentation (SOAR_BUILDER_DESIGN.md section 4.6; the Console board A7's right column): its header
// (category tile, name, where it lives and what it does, its star), what it changes (said first when it changes
// something), its description, what it needs (inputs, parameters) and gives back (output datapaths), then its facts,
// what really runs and what the engine does with its output; the footer (Copy identifier, Add to playbook) stays in view. Shown in the catalogue (with
// Back), as the Apps page's right column and in a block's Info tab. Everything comes from actionDoc.ts; every API
// string is a text node (visibleText, Breakable), nothing is cut, and the tables become key and type rows when the
// doc is narrower than 560px.
import type { CatalogApp, CatalogEntry } from "./catalog"
import { computed, nextTick, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { iconFromOs } from "@/utils"
import { buildActionDoc } from "./actionDoc"
import Breakable from "./Breakable.vue"
import { entryBadges } from "./catalog"
import { writeClipboard } from "./clipboard"
import { DEST_KEYS_LABEL, stepsCountText } from "./shuffle"
import ShuffleCredentialRecheck from "./ShuffleCredentialRecheck.vue"
import ShuffleCredentialSetup from "./ShuffleCredentialSetup.vue"
import ShuffleDestKeys from "./ShuffleDestKeys.vue"
import { credentialSetup } from "./shuffleLibrary"
import ShuffleRiskReasons from "./ShuffleRiskReasons.vue"
import { RISK_UNCHECKED_RUN_HINT, RISK_UNCHECKED_TAG } from "./shuffleRuns"
import ShuffleRunsBlocked from "./ShuffleRunsBlocked.vue"
import { RISK_REASONS_HEAD } from "./shuffleWaiting"
import ShuffleWorkflowSteps from "./ShuffleWorkflowSteps.vue"
import { HIDDEN_CHARS_WARNING, visibleText } from "./untrustedText"

const props = withDefaults(
	defineProps<{
		entry: CatalogEntry
		app: CatalogApp | null
		favourite?: boolean
		/** The selected block's label: "Add after" puts the new block after it. */
		addAfterLabel?: string | null
		showBack?: boolean
	}>(),
	{ favourite: false, addAfterLabel: null, showBack: false }
)

const emit = defineEmits<{
	(e: "back"): void
	(e: "add", entry: CatalogEntry): void
	(e: "add-after", entry: CatalogEntry): void
	(e: "star", key: string): void
}>()

const PARAM_COLUMNS = ["Parameter", "Required", "Type", "Default", "Description"] as const
/** What an empty cell reads in the table (actionDoc's "—"); narrow, a line that would only say "—" is left out. */
const NONE = "—"
const INPUT_COLUMNS = ["Input", "Required", "Kind", "Accepts", "Help"] as const
const OUTPUT_COLUMNS = ["Data path", "Type", "Contains", "Description"] as const

const uid = `rb-doc-${useId()}`
const rootRef = ref<HTMLElement | null>(null)
const backRef = ref<HTMLElement | null>(null)
const titleRef = ref<HTMLElement | null>(null)
const status = ref("")
const COPY_FAILED = "Couldn't copy; select the text instead"

const doc = computed(() => buildActionDoc(props.entry, props.app))
const badges = computed(() => entryBadges(props.entry))
/** A block that only reads: its risk line needn't come before what the block does. */
const onlyReads = computed(() => doc.value.risk.tone === "success")
/** Where the action lives, under its name: the breadcrumb without the name itself (it is the title above). */
const crumbs = computed(() => doc.value.breadcrumb.filter((c, i, all) => !(i === all.length - 1 && all.length > 1 && c === props.entry.displayName)))
const isShuffleEntry = computed(() => (props.entry.meta.kind === "shuffle" || props.entry.meta.kind === "shuffle_category") && !!props.entry.meta.shuffle)
const credentialNeeded = computed(() => {
	const sh = props.entry.meta.shuffle
	return isShuffleEntry.value && !!sh && credentialSetup(sh).needed
})
const workflowSteps = computed(() => (props.entry.meta.kind === "shuffle_workflow" ? (props.entry.meta.shuffle?.stepsDetail ?? []) : []))
// how many steps the workflow runs (Shuffle lists at most 50 of them)
const workflowTotal = computed(() => props.entry.meta.shuffle?.steps ?? null)
const riskReasons = computed(() => (props.entry.meta.kind === "shuffle_workflow" ? (props.entry.meta.shuffle?.riskReasons ?? []) : []))
// SBD-4: a workflow listing's `dest_keys` and `whole_argument_to_destination`
const riskUnchecked = computed(() => props.entry.meta.kind === "shuffle_workflow" && props.entry.meta.shuffle?.riskUnchecked === true)
const destKeys = computed(() => (props.entry.meta.kind === "shuffle_workflow" ? (props.entry.meta.shuffle?.destKeys ?? []) : []))
const wholeArgument = computed(() => props.entry.meta.kind === "shuffle_workflow" && props.entry.meta.shuffle?.wholeArgumentToDestination === true)
const osIcon = computed(() => iconFromOs(props.entry.os))
const headIcon = computed(() => (props.entry.os === "Any" ? props.entry.icon : osIcon.value))

async function copyText(text: string, done: string) {
	status.value = (await writeClipboard(text)) ? done : COPY_FAILED
}
function copyIdentifier() {
	copyText(props.entry.identifier, "Copied identifier")
}
/** Copies the path alone: what the inspector's path box takes after choosing 'Output of' this block. */
function copyDatapath(text: string) {
	copyText(text, `Copied path ${visibleText(text)}`)
}

/** Focuses Back when there is one, else the title (after the doc opens). */
function focus() {
	;(backRef.value ?? titleRef.value)?.focus()
}

// another entry starts at its top, with no old status line
watch(
	() => props.entry.key,
	() => {
		status.value = ""
		nextTick(() => {
			const scroller = rootRef.value?.closest(".rb-doc-scroll") as HTMLElement | null
			if (scroller) scroller.scrollTop = 0
		})
	}
)

defineExpose({ focus })
</script>

<style scoped lang="scss">
.rb-doc {
	display: flex;
	flex-direction: column;
	width: 100%;
	min-width: 0;
	min-height: 100%;
	color: var(--rb-fg);
	background: var(--rb-pane);
	font-size: 13px;
	line-height: 1.35;
	container: rbdoc / inline-size;
}
.rb-doc-backrow {
	flex: none;
	padding: 8px 12px 0;
}
.rb-doc-title {
	margin: 0;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
/* under the name: where the action lives, then what it does in a word ("Wazuh · Read-only") */
.rb-doc-sub {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0 5px;
	min-width: 0;
}
.rb-doc-crumbs {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0 5px;
	min-width: 0;
	.rb-doc-crumb {
		min-width: 0;
		overflow-wrap: anywhere;
	}
}
.rb-doc-star {
	align-self: flex-start;
	&.on {
		color: var(--rb-ink-primary);
	}
}
.rb-doc-body {
	display: flex;
	flex-direction: column;
	flex: 1 0 auto;
	gap: 14px;
	min-width: 0;
	padding: 12px;
}
.rb-doc-ident {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 10px;
	min-width: 0;
	font-size: 12px;
	.rb-doc-ident-label {
		font-size: 11px;
		font-weight: 600;
		color: var(--rb-fg-2);
	}
	.rb-doc-ident-value {
		min-width: 0;
		padding: 1px 6px;
		border-radius: var(--rb-rs);
		background: var(--rb-fill);
		color: var(--rb-fg);
	}
}
.rb-doc-icon-btn {
	flex: none;
}
.rb-doc-badges {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}
.rb-doc-badge {
	min-width: 0;
	flex: 0 1 auto;
	overflow-wrap: anywhere;
}
/* label and value rows (the board's key / type lines) */
.rb-doc-facts {
	display: grid;
	grid-template-columns: minmax(90px, max-content) minmax(0, 1fr);
	gap: 6px 12px;
	margin: 0;
	font-size: 12px;
	line-height: 1.4;
	dt {
		font-weight: 500;
		color: var(--rb-fg-2);
	}
	dd {
		min-width: 0;
		margin: 0;
		overflow-wrap: break-word;
	}
}
/* a notice (`.rbc-al`): the tone sets its hue; its text stays in the foreground ink */
.rb-doc-callout {
	font-size: 12px;
	line-height: 1.45;
	overflow-wrap: break-word;
	> div {
		min-width: 0;
	}
	&.tone-primary {
		--rbc-k: var(--primary-color);
		--rbc-ki: var(--rb-ink-primary);
	}
	&.tone-success {
		--rbc-k: var(--success-color);
		--rbc-ki: var(--rb-ink-success);
	}
	&.tone-warning {
		--rbc-k: var(--warning-color);
		--rbc-ki: var(--rb-ink-warning);
	}
	&.tone-error {
		--rbc-k: var(--error-color);
		--rbc-ki: var(--rb-ink-error);
	}
	&.tone-info {
		--rbc-k: var(--info-color);
		--rbc-ki: var(--rb-ink-info);
	}
	&.tone-muted {
		--rbc-k: var(--rb-fg-3);
		--rbc-ki: var(--rb-fg-2);
	}
}
.rb-doc-section {
	position: relative;
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
	h3 {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px;
		margin: 0;
		font-size: 11px;
		font-weight: 600;
		line-height: 1.3;
		letter-spacing: 0.01em;
		color: var(--rb-fg-2);
	}
}
.rb-doc-ds-points,
.rb-doc-ds-recipe ol {
	margin: 0 0 8px;
	padding-left: 18px;
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 12px;
	line-height: 1.5;
	li + li {
		margin-top: 3px;
	}
}
.rb-doc-ds-recipe {
	min-width: 0;
	h4 {
		margin: 8px 0 4px;
		font-size: 12px;
		font-weight: 600;
		color: var(--rb-fg);
	}
}
.rb-doc-count {
	font-variant-numeric: tabular-nums;
}
.rb-doc-desc {
	margin: 0;
	min-width: 0;
	white-space: pre-wrap;
	overflow-wrap: break-word;
	line-height: 1.45;
	color: var(--rb-fg-2);
	&.muted {
		color: var(--rb-fg-3);
	}
}
.rb-doc-note {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	margin: 0;
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 12px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	> :first-child {
		flex: none;
	}
	&.warn {
		color: var(--rb-ink-warning);
	}
}
.rb-doc-table {
	width: 100%;
	table-layout: fixed;
	border-collapse: collapse;
	font-size: 12px;
	line-height: 1.4;
	th {
		padding: 5px 8px;
		border-bottom: 1px solid var(--rb-hair);
		background: color-mix(in srgb, var(--rb-fg) 2.5%, transparent);
		color: var(--rb-fg-2);
		font-size: 11px;
		font-weight: 600;
		text-align: left;
		overflow-wrap: anywhere;
	}
	td {
		padding: 6px 8px;
		border-bottom: 1px solid var(--rb-hair);
		vertical-align: top;
		overflow-wrap: anywhere;
	}
	tr.child td:first-child {
		padding-left: 22px;
	}
}
/* a table's caption and the description's heading: read out, not shown (the heading above, and the place, say it) */
.rb-doc-caption,
.rb-doc-section h3.rb-doc-sr {
	position: absolute;
	display: block;
	width: 1px;
	height: 1px;
	margin: -1px;
	padding: 0;
	overflow: hidden; /* rb-clip: sr-only, hides no readable text */
	clip-path: inset(50%);
	white-space: nowrap; /* rb-nowrap: sr-only */
}
.rb-doc-cell-label {
	display: none;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg-3);
}
.rb-doc-cell-main {
	display: block;
	font-weight: 600;
	overflow-wrap: break-word;
}
.rb-doc-cell-sub {
	display: block;
	margin-top: 2px;
	color: var(--rb-fg-2);
	font-size: 11px;
}
.rb-doc-prose {
	display: block;
	overflow-wrap: break-word;
	white-space: pre-wrap;
}
.rb-doc-req {
	font-weight: 600;
	color: var(--rb-ink-warning);
}
.rb-doc-muted {
	color: var(--rb-fg-3);
}
.rb-doc-path {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	> :first-child {
		min-width: 0;
	}
}
.rb-doc-optional,
.rb-doc-refuses {
	margin-top: 3px;
}
.rb-doc-link {
	display: inline-flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	color: var(--rb-ink-primary);
	&:hover {
		text-decoration: underline;
	}
}
/* the footer (board A7): Copy identifier, then the add buttons; it stays at the pane's foot */
.rb-doc-bar {
	position: sticky;
	bottom: 0;
	z-index: 1;
	display: flex;
	flex-direction: column;
	flex: none;
	gap: 4px;
	padding: 8px 12px;
	border-top: 1px solid var(--rb-hair);
	background: var(--rb-pane);
}
.rb-doc-bar-buttons {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: flex-end;
	gap: 8px;
	min-height: 32px;
	/* Copy identifier keeps the left; the add buttons the right, also when they take a line of their own */
	> :first-child {
		margin-right: auto;
	}
}
.rb-doc-btn {
	min-width: 0;
	flex: 0 1 auto;
	overflow-wrap: anywhere;
}
.rb-doc-status {
	margin: 0;
	font-size: 12px;
	color: var(--rb-ink-success);
	overflow-wrap: anywhere;
	&:empty {
		display: none;
	}
}

.rb-doc-badge.tone-primary {
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
}
.rb-doc-badge.tone-success {
	color: var(--rb-ink-success);
	background: color-mix(in srgb, var(--success-color) var(--rb-tint), transparent);
}
.rb-doc-badge.tone-warning {
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
}
.rb-doc-badge.tone-error {
	color: var(--rb-ink-error);
	background: color-mix(in srgb, var(--error-color) var(--rb-tint), transparent);
}
.rb-doc-badge.tone-info {
	color: var(--rb-ink-info);
	background: color-mix(in srgb, var(--info-color) var(--rb-tint), transparent);
}
.rb-doc-badge.tone-muted {
	color: var(--rb-fg-2);
	background: var(--rb-fill);
}

/* narrower than 560px (the catalogue, the Apps page's 340px column): each table row is a key and type line */
@container rbdoc (max-width: 560px) {
	.rb-doc-table thead {
		display: none;
	}
	.rb-doc-table,
	.rb-doc-table tbody,
	.rb-doc-table tr,
	.rb-doc-table td {
		display: block;
		width: 100%;
	}
	.rb-doc-table tr {
		padding: 6px 0;
		border-bottom: 1px solid var(--rb-hair);
	}
	.rb-doc-table td {
		padding: 2px 0;
		border-bottom: none;
	}
	.rb-doc-table tr.child td:first-child {
		padding-left: 14px;
	}
	.rb-doc-cell-label {
		display: block;
	}
	/* DE-10: the facts keep two columns (label, value) down to 300px (the Apps page's 340px column shows them so) */
	.rb-doc-facts {
		grid-template-columns: max-content minmax(0, 1fr);
	}
	/* DE-10: a parameter reads heading, then "Required · Type · Default" on one wrapping line, then its description */
	.rb-doc-table tr.rb-doc-param {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
	}
	.rb-doc-table tr.rb-doc-param td {
		width: auto;
		min-width: 0;
		max-width: 100%;
	}
	.rb-doc-table tr.rb-doc-param td:first-child,
	.rb-doc-table tr.rb-doc-param td:last-child {
		flex: 0 0 100%;
	}
	.rb-doc-table tr.rb-doc-param td:nth-child(3)::before,
	.rb-doc-table tr.rb-doc-param td:nth-child(4)::before {
		content: "·";
		margin: 0 6px;
		color: var(--rb-fg-3);
	}
	/* DE-10: a parameter without a default says nothing of it on the narrow line ("· Default —" would read as a value) */
	.rb-doc-table tr.rb-doc-param td.rb-doc-param-nodefault {
		display: none;
	}
	/* a line that would only say "—" */
	.rb-doc-table tr td.rb-doc-cell-none {
		display: none;
	}
	/* prose under the name says what it is without a label */
	.rb-doc-table tr td:last-child .rb-doc-cell-label {
		display: none;
	}
	/* the heading needs no label, and "Required" / "Optional" says what it is */
	.rb-doc-table tr.rb-doc-param td:first-child .rb-doc-cell-label,
	.rb-doc-table tr.rb-doc-param td:nth-child(2) .rb-doc-cell-label {
		display: none;
	}
	.rb-doc-table tr.rb-doc-param td:nth-child(3) .rb-doc-cell-label,
	.rb-doc-table tr.rb-doc-param td:nth-child(4) .rb-doc-cell-label {
		display: inline;
		margin-right: 4px;
	}
	/* the board's key and type line: what the action needs (its name, then "Required · kind") and gives back (the
	   path, then its type), each on one wrapping line; what it accepts or holds follows under it, labelled */
	.rb-doc-table tr.rb-doc-input,
	.rb-doc-table tr.rb-doc-output {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0 10px;
	}
	.rb-doc-table tr.rb-doc-input td,
	.rb-doc-table tr.rb-doc-output td {
		width: auto;
		min-width: 0;
		max-width: 100%;
	}
	.rb-doc-table tr.rb-doc-input td:first-child,
	.rb-doc-table tr.rb-doc-output td:first-child {
		flex: 1 1 45%;
	}
	.rb-doc-table tr.rb-doc-input td:nth-child(2),
	.rb-doc-table tr.rb-doc-input td:nth-child(3),
	.rb-doc-table tr.rb-doc-output td:nth-child(2) {
		flex: 0 1 auto;
		color: var(--rb-fg-3);
	}
	.rb-doc-table tr.rb-doc-input td:nth-child(n + 4),
	.rb-doc-table tr.rb-doc-output td:nth-child(n + 3) {
		flex: 0 0 100%;
		color: var(--rb-fg-2);
	}
	.rb-doc-table tr.rb-doc-input td:first-child .rb-doc-cell-label,
	.rb-doc-table tr.rb-doc-input td:nth-child(2) .rb-doc-cell-label,
	.rb-doc-table tr.rb-doc-input td:nth-child(3) .rb-doc-cell-label,
	.rb-doc-table tr.rb-doc-output td:first-child .rb-doc-cell-label,
	.rb-doc-table tr.rb-doc-output td:nth-child(2) .rb-doc-cell-label {
		display: none;
	}
	.rb-doc-table tr.rb-doc-input td:nth-child(4) .rb-doc-cell-label,
	.rb-doc-table tr.rb-doc-output td:nth-child(3) .rb-doc-cell-label {
		display: inline;
		margin-right: 6px;
	}
	.rb-doc-table tr.rb-doc-input td:nth-child(n + 4) .rb-doc-prose,
	.rb-doc-table tr.rb-doc-output td:nth-child(n + 3) .rb-doc-prose {
		display: inline;
	}
	.rb-doc-table tr.rb-doc-input .rb-doc-cell-main {
		font-weight: 500;
	}
}

/* DE-10: narrower than 300px (the catalogue at its narrowest) the facts stack, a label over its value */
@container rbdoc (max-width: 300px) {
	.rb-doc-facts {
		grid-template-columns: minmax(0, 1fr);
		dt {
			margin-top: 4px;
		}
	}
}
</style>
