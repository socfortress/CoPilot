<template>
	<article ref="rootRef" class="rb-doc" :aria-labelledby="`${uid}-title`">
		<button v-if="showBack" ref="backRef" type="button" class="rb-doc-back" @click="emit('back')">
			<Icon name="carbon:arrow-left" :size="14" />
			Back
		</button>

		<nav class="rb-doc-crumbs" aria-label="Breadcrumb">
			<template v-for="(c, i) in doc.breadcrumb" :key="i">
				<span v-if="i" class="rb-doc-sep" aria-hidden="true">›</span>
				<span class="rb-doc-crumb">{{ visibleText(c) }}</span>
			</template>
		</nav>

		<div class="rb-doc-head">
			<span class="rb-doc-tile" :class="`cat-${entry.category}`"><Icon :name="headIcon" :size="20" /></span>
			<h2 :id="`${uid}-title`" ref="titleRef" class="rb-doc-title" tabindex="-1">{{ visibleText(entry.displayName) }}</h2>
		</div>

		<div class="rb-doc-ident">
			<span class="rb-doc-ident-label">{{ doc.identifierLabel }}</span>
			<code class="rb-doc-ident-value"><Breakable :text="entry.identifier" mono /></code>
			<button type="button" class="rb-doc-icon-btn" aria-label="Copy identifier" @click="copyIdentifier">
				<Icon name="carbon:copy" :size="13" />
			</button>
		</div>

		<div class="rb-doc-badges">
			<span v-for="b in badges" :key="b.key" class="rb-doc-badge" :class="`tone-${b.tone}`">
				<Icon :name="b.icon" :size="11" />
				{{ b.word }}
			</span>
			<span class="rb-doc-badge tone-muted">
				<Icon :name="entry.os === 'Any' ? 'carbon:function' : osIcon" :size="11" />
				{{ entry.os === "Any" ? "Any OS" : entry.os }}
			</span>
		</div>

		<!-- DE-10: what it does first (the risk, then the description), then its facts, then the Shuffle notices -->
		<div class="rb-doc-callout" :class="`tone-${doc.risk.tone}`" role="note">
			<Icon :name="doc.risk.icon" :size="15" />
			<div>
				<strong>{{ doc.risk.word }}.</strong>
				{{ doc.risk.sentence }}
			</div>
		</div>

		<div v-if="doc.hiddenChars" class="rb-doc-callout tone-warning" role="note">
			<Icon name="carbon:warning-alt-filled" :size="15" />
			<div>{{ HIDDEN_CHARS_WARNING }}</div>
		</div>

		<section class="rb-doc-section" :aria-labelledby="`${uid}-desc`">
			<h3 :id="`${uid}-desc`">Description</h3>
			<p class="rb-doc-desc" :class="{ muted: doc.descriptionEmpty }">{{ visibleText(doc.description) }}</p>
		</section>

		<dl class="rb-doc-facts">
			<template v-for="f in doc.facts" :key="f.label">
				<dt>{{ f.label }}</dt>
				<dd>{{ visibleText(f.value) }}</dd>
			</template>
		</dl>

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
						<td role="cell">
							<span class="rb-doc-cell-label">{{ PARAM_COLUMNS[2] }}</span>
							<span>{{ visibleText(p.type) }}</span>
							<span v-if="p.enumValues.length" class="rb-doc-cell-sub">One of: {{ visibleText(p.enumValues.join(", ")) }}</span>
						</td>
						<td role="cell" :class="{ 'rb-doc-param-nodefault': p.default === NO_DEFAULT }">
							<span class="rb-doc-cell-label">{{ PARAM_COLUMNS[3] }}</span>
							<Breakable :text="p.default" mono />
						</td>
						<td role="cell">
							<span class="rb-doc-cell-label">{{ PARAM_COLUMNS[4] }}</span>
							<span class="rb-doc-prose">{{ visibleText(p.description) }}</span>
						</td>
					</tr>
				</tbody>
			</table>
		</section>

		<section class="rb-doc-section" :aria-labelledby="`${uid}-inputs`">
			<h3 :id="`${uid}-inputs`">
				Inputs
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
						<td role="cell">
							<span class="rb-doc-cell-label">{{ INPUT_COLUMNS[4] }}</span>
							<span v-if="inp.help" class="rb-doc-prose">{{ visibleText(inp.help) }}</span>
							<span v-if="inp.startsAs" class="rb-doc-cell-sub">
								Starts as
								<Breakable :text="inp.startsAs" mono />
							</span>
							<span v-if="inp.refusesUntrusted" class="rb-doc-badge tone-warning rb-doc-refuses">
								<Icon name="carbon:locked" :size="11" />
								Refuses untrusted data
							</span>
							<span v-if="!inp.help && !inp.startsAs && !inp.refusesUntrusted" class="rb-doc-muted">—</span>
						</td>
					</tr>
				</tbody>
			</table>
		</section>

		<section class="rb-doc-section" :aria-labelledby="`${uid}-outputs`">
			<h3 :id="`${uid}-outputs`">
				Output datapaths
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
									<button type="button" class="rb-doc-icon-btn" :aria-label="`Copy ${visibleText(o.copyText)}`" @click="copyDatapath(o.copyText)">
										<Icon name="carbon:copy" :size="12" />
									</button>
								</span>
							</td>
							<td role="cell">
								<span class="rb-doc-cell-label">{{ OUTPUT_COLUMNS[1] }}</span>
								<span>{{ o.typeWord }}</span>
								<span v-if="o.optional" class="rb-doc-badge tone-muted rb-doc-optional">Optional</span>
							</td>
							<td role="cell">
								<span class="rb-doc-cell-label">{{ OUTPUT_COLUMNS[2] }}</span>
								<span class="rb-doc-prose">{{ o.containsWords || "—" }}</span>
							</td>
							<td role="cell">
								<span class="rb-doc-cell-label">{{ OUTPUT_COLUMNS[3] }}</span>
								<span class="rb-doc-prose">{{ visibleText(o.description) || "—" }}</span>
							</td>
						</tr>
					</tbody>
				</table>
			</template>
		</section>

		<section class="rb-doc-section" :aria-labelledby="`${uid}-safety`">
			<h3 :id="`${uid}-safety`">Data safety</h3>
			<div class="rb-doc-callout" :class="`tone-${doc.safety.tone}`">
				<Icon :name="doc.safety.icon" :size="15" />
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

		<div class="rb-doc-bar">
			<div class="rb-doc-bar-buttons">
				<button type="button" class="rb-doc-btn primary" :disabled="!entry.available" @click="emit('add', entry)">
					<Icon name="carbon:add" :size="14" />
					{{ addAfterLabel ? "Add as a new block" : "Add to playbook" }}
				</button>
				<button v-if="addAfterLabel" type="button" class="rb-doc-btn" :disabled="!entry.available" @click="emit('add-after', entry)">
					<Icon name="carbon:flow" :size="14" />
					Add after {{ visibleText(addAfterLabel) }}
				</button>
				<button
					type="button"
					class="rb-doc-btn rb-doc-star"
					:class="{ on: favourite }"
					:aria-pressed="favourite ? 'true' : 'false'"
					:aria-label="favourite ? `Unstar ${visibleText(entry.displayName)}` : `Star ${visibleText(entry.displayName)}`"
					@click="emit('star', entry.key)"
				>
					<Icon :name="favourite ? 'carbon:star-filled' : 'carbon:star'" :size="14" />
					{{ favourite ? "Starred" : "Star" }}
				</button>
				<button type="button" class="rb-doc-btn" @click="copyIdentifier">
					<Icon name="carbon:copy" :size="14" />
					Copy identifier
				</button>
			</div>
			<p v-if="!entry.available" class="rb-doc-note warn">
				<Icon name="carbon:warning-alt" :size="12" />
				<span>Not available: {{ visibleText(entry.unavailableReason) }}</span>
			</p>
			<p class="rb-doc-status" role="status" aria-live="polite">{{ status }}</p>
		</div>
	</article>
</template>

<script setup lang="ts">
// An action's documentation (SOAR_BUILDER_DESIGN.md section 4.6): what it runs, who may run it, what it
// risks, its parameters, inputs and output datapaths, and what the engine does with its output. Shown in
// the Apps & Actions pane (with Back) and as the Apps page's right column. Everything comes from
// actionDoc.ts; every API string is a text node (visibleText, Breakable), nothing is cut, and the tables
// stack into labelled rows when the doc is narrower than 560px.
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
/** What a parameter without a default reads in the table (actionDoc's "—"); narrow, its "· Default —" is left out. */
const NO_DEFAULT = "—"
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
	display: block;
	width: 100%;
	min-width: 0;
	padding: 12px 14px 0;
	color: var(--rb-fg);
	background: var(--rb-surface);
	container: rbdoc / inline-size;
}
.rb-doc-back {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	margin-bottom: 8px;
	padding: 2px 8px 2px 4px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	&:hover {
		border-color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-doc-crumbs {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 2px 6px;
	min-width: 0;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	.rb-doc-crumb {
		min-width: 0;
		overflow-wrap: break-word;
	}
	.rb-doc-sep {
		color: var(--rb-fg-3);
	}
}
.rb-doc-head {
	display: flex;
	align-items: flex-start;
	gap: 10px;
	margin-top: 6px;
	min-width: 0;
}
.rb-doc-tile {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	flex-shrink: 0;
	width: 34px;
	height: 34px;
	border-radius: 8px;
	color: var(--rb-cat-investigate);
	background: color-mix(in srgb, var(--rb-cat-investigate) var(--rb-tint), transparent);
	&.cat-write {
		color: var(--rb-cat-write);
		background: color-mix(in srgb, var(--rb-cat-write) var(--rb-tint), transparent);
	}
	&.cat-change {
		color: var(--rb-cat-change);
		background: color-mix(in srgb, var(--rb-cat-change) var(--rb-tint), transparent);
	}
	&.cat-logic {
		color: var(--rb-cat-logic);
		background: color-mix(in srgb, var(--rb-cat-logic) var(--rb-tint), transparent);
	}
	&.cat-prompt {
		color: var(--rb-cat-prompt);
		background: color-mix(in srgb, var(--rb-cat-prompt) var(--rb-tint), transparent);
	}
	&.cat-playbook {
		color: var(--rb-cat-playbook);
		background: color-mix(in srgb, var(--rb-cat-playbook) var(--rb-tint), transparent);
	}
}
.rb-doc-title {
	min-width: 0;
	margin: 4px 0 0;
	overflow-wrap: break-word;
	font-size: 17px;
	font-weight: 700;
	line-height: 1.3;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
.rb-doc-ident {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	margin-top: 8px;
	min-width: 0;
	font-size: 12px;
	.rb-doc-ident-label {
		font-weight: 600;
		color: var(--rb-fg-2);
	}
	.rb-doc-ident-value {
		min-width: 0;
		padding: 1px 6px;
		border-radius: 5px;
		background: var(--rb-sunken);
		color: var(--rb-fg);
	}
}
.rb-doc-icon-btn {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	flex-shrink: 0;
	width: 22px;
	height: 22px;
	border: 1px solid transparent;
	border-radius: 5px;
	background: transparent;
	color: var(--rb-fg-2);
	cursor: pointer;
	&:hover {
		border-color: var(--rb-line);
		color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-doc-badges {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
	margin-top: 8px;
}
.rb-doc-badge {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	padding: 1px 7px;
	border-radius: 999px;
	overflow-wrap: break-word;
	font-size: 11px;
	font-weight: 600;
}
.rb-doc-facts {
	display: grid;
	grid-template-columns: minmax(90px, max-content) minmax(0, 1fr);
	gap: 4px 12px;
	margin: 12px 0 0;
	font-size: 12px;
	dt {
		font-weight: 600;
		color: var(--rb-fg-2);
	}
	dd {
		min-width: 0;
		margin: 0;
		overflow-wrap: break-word;
	}
}
.rb-doc-callout {
	display: flex;
	align-items: flex-start;
	gap: 8px;
	margin-top: 12px;
	padding: 8px 10px;
	border-radius: 8px;
	font-size: 12.5px;
	line-height: 1.45;
	overflow-wrap: break-word;
	> :first-child {
		flex-shrink: 0;
		margin-top: 2px;
	}
	> div {
		min-width: 0;
	}
}
.rb-doc-section {
	margin-top: 16px;
	min-width: 0;
	h3 {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px;
		margin: 0 0 6px;
		font-size: 12px;
		font-weight: 700;
		text-transform: uppercase;
		letter-spacing: 0.04em;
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
		font-size: 12.5px;
		font-weight: 700;
		color: var(--rb-fg);
	}
}
.rb-doc-count {
	font-weight: 600;
	text-transform: none;
	letter-spacing: 0;
	font-variant-numeric: tabular-nums;
}
.rb-doc-desc {
	margin: 0;
	min-width: 0;
	white-space: pre-wrap;
	overflow-wrap: break-word;
	font-size: 12.5px;
	line-height: 1.5;
	&.muted {
		color: var(--rb-fg-2);
	}
}
.rb-doc-note {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	margin: 0 0 6px;
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 12px;
	color: var(--rb-fg-2);
	&.warn {
		color: var(--rb-ink-warning);
	}
}
.rb-doc-table {
	width: 100%;
	table-layout: fixed;
	border-collapse: collapse;
	font-size: 12px;
	th {
		padding: 5px 8px;
		border-bottom: 1px solid var(--rb-line);
		background: var(--rb-sunken);
		color: var(--rb-fg-2);
		font-size: 11px;
		font-weight: 700;
		text-align: left;
		text-transform: uppercase;
		letter-spacing: 0.04em;
		overflow-wrap: anywhere;
	}
	td {
		padding: 6px 8px;
		border-bottom: 1px solid var(--rb-line);
		vertical-align: top;
		overflow-wrap: anywhere;
	}
	tr.child td:first-child {
		padding-left: 22px;
	}
}
.rb-doc-caption {
	caption-side: top;
	padding: 0 0 4px;
	text-align: left;
	font-size: 11px;
	color: var(--rb-fg-3);
}
.rb-doc-cell-label {
	display: none;
	font-size: 11px;
	font-weight: 700;
	text-transform: uppercase;
	letter-spacing: 0.04em;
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
	font-size: 11.5px;
}
.rb-doc-prose {
	display: block;
	overflow-wrap: break-word;
	white-space: pre-wrap;
}
.rb-doc-req {
	font-weight: 700;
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
.rb-doc-bar {
	position: sticky;
	bottom: 0;
	z-index: 1;
	margin: 16px -14px 0;
	padding: 10px 14px;
	border-top: 1px solid var(--rb-line);
	background: var(--rb-surface);
}
.rb-doc-bar-buttons {
	display: flex;
	flex-wrap: wrap;
	gap: 6px;
}
.rb-doc-btn {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	min-width: 0;
	padding: 4px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 12.5px;
	font-weight: 600;
	text-align: left;
	overflow-wrap: anywhere;
	cursor: pointer;
	&:hover:not(:disabled) {
		border-color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
	&:disabled {
		cursor: not-allowed;
		opacity: 0.55;
	}
	&.primary {
		border-color: var(--primary-color);
		background: var(--primary-color);
		color: var(--bg-default-color);
	}
	&.rb-doc-star.on :deep(.n-icon) {
		color: var(--warning-color);
	}
}
.rb-doc-status {
	min-height: 1.4em;
	margin: 6px 0 0;
	font-size: 12px;
	color: var(--rb-ink-success);
	overflow-wrap: anywhere;
}

.tone-primary {
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
}
.tone-success {
	color: var(--rb-ink-success);
	background: color-mix(in srgb, var(--success-color) var(--rb-tint), transparent);
}
.tone-warning {
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
}
.tone-error {
	color: var(--rb-ink-error);
	background: color-mix(in srgb, var(--error-color) var(--rb-tint), transparent);
}
.tone-info {
	color: var(--rb-ink-info);
	background: color-mix(in srgb, var(--info-color) var(--rb-tint), transparent);
}
.tone-muted {
	color: var(--rb-fg-2);
	background: var(--rb-sunken);
}

/* narrower than 560px (the 300px pane): each table row stacks into labelled lines */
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
		border-bottom: 1px solid var(--rb-line);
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
	/* DE-10: with the table a block, a table caption shrank to its narrowest word (one word a line): a plain line now */
	.rb-doc-caption {
		display: block;
		width: 100%;
	}
	/* DE-10: the facts keep two columns (label, value) down to 360px */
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
}

/* DE-10: narrower than 360px the facts stack, a label over its value */
@container rbdoc (max-width: 360px) {
	.rb-doc-facts {
		grid-template-columns: minmax(0, 1fr);
		dt {
			margin-top: 4px;
		}
	}
}
</style>
