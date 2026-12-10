<template>
	<div v-if="!customer" class="rb-uc-alone">
		<p class="rb-uc-muted" data-test="uc-no-customer">{{ noCustomerText }}</p>
		<button v-if="openRunInputs" type="button" class="rb-uc-btn" data-test="uc-open-run-inputs" @click="openRunInputs()">
			<Icon name="carbon:play-filled-alt" :size="12" />
			Open Start · run inputs
		</button>
	</div>
	<section v-else class="rb-uc" :aria-labelledby="`${uid}-toggle`" data-test="uc-section">
		<button
			:id="`${uid}-toggle`"
			type="button"
			class="rb-uc-toggle"
			:aria-expanded="open ? 'true' : 'false'"
			:aria-controls="`${uid}-body`"
			data-test="uc-toggle"
			@click="toggle"
		>
			<Icon :name="open ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
			Shuffle use-cases
			<span class="rb-uc-hint">
				Templates CoPilot offers for the use-cases Shuffle lists, for <bdi data-test="uc-customer">{{ visibleText(customer) }}</bdi> (read only)
			</span>
		</button>

		<!-- only the status lines announce themselves (role status / alert); the list is never read out as it arrives -->
		<div v-if="open" :id="`${uid}-body`" class="rb-uc-body" :aria-busy="loading ? 'true' : 'false'">
			<span v-if="loading" class="rb-uc-loading" role="status" data-test="uc-loading">
				<Icon name="carbon:circle-dash" :size="12" class="rb-uc-spin" />
				Reading Shuffle's use-cases
			</span>
			<!-- SB-1D: a shared org (or no Shuffle) for this customer: nothing is offered, said once, never retried -->
			<p v-if="shownBlock" class="rb-uc-blocked" role="status" data-test="uc-blocked" :data-kind="shownBlock.kind">{{ visibleText(shownBlock.text) }}</p>
			<div
				v-else-if="failure"
				class="rb-uc-failure"
				:class="calm ? 'calm' : 'error'"
				:role="calm ? 'status' : 'alert'"
				data-test="uc-failure"
				:data-kind="failure.kind"
			>
				<span class="rb-uc-text" data-test="uc-failure-text">{{ visibleText(failure.message) }}</span>
				<button
					v-if="failure.retryable"
					type="button"
					class="rb-uc-btn"
					:aria-disabled="loading || waitLeft > 0 ? 'true' : undefined"
					data-test="uc-retry"
					@click="retry"
				>
					<Icon name="carbon:renew" :size="12" />
					Try again<span v-if="waitLeft > 0" aria-hidden="true" data-test="uc-retry-wait"> in {{ waitLeft }} s</span>
				</button>
				<span v-if="failure.retryable && retryAt !== null && waitLeft <= 0" class="rb-uc-sr" data-test="uc-wait-over">You can try again</span>
				<p v-if="remembered" class="rb-uc-note" data-test="uc-remembered">{{ REMEMBERED_TEXT }}</p>
			</div>

			<template v-if="view && !shownBlock">
				<p v-if="searchNote" class="rb-uc-muted" data-test="uc-search-note">{{ searchNote }}</p>
				<ul v-if="rows.length" class="rb-uc-list" aria-label="Templates offered for Shuffle's use-cases" data-test="uc-templates">
					<li v-for="r in rows" :key="r.t.id" class="rb-uc-row" :data-id="r.t.id" data-test="uc-template">
						<div class="rb-uc-head">
							<span class="rb-uc-name" data-test="uc-template-name">{{ visibleText(r.t.name) }}</span>
							<span class="rb-uc-tag" data-test="uc-source-tag">{{ SOURCE_TAG }}</span>
						</div>
						<p v-if="r.t.description" class="rb-uc-desc" data-test="uc-template-desc">{{ visibleText(r.t.description) }}</p>
						<div v-if="r.chips.length" class="rb-uc-chips">
							<span
								v-for="c in r.chips"
								:key="c.name"
								class="rb-uc-chip"
								:class="{ missing: c.missing }"
								:data-missing="c.missing ? 'true' : undefined"
								data-test="uc-category"
							>
								<Icon v-if="c.missing" name="carbon:warning-alt" :size="12" />
								Any {{ visibleText(c.display) }} tool
							</span>
						</div>
						<span v-for="(m, i) in r.missingTools" :key="`tool${i}`" class="rb-uc-missing" data-test="uc-missing-tool">
							<Icon name="carbon:warning-alt" :size="12" />
							<span>{{ visibleText(m) }}</span>
						</span>
						<p v-if="r.t.based_on" class="rb-uc-note" data-test="uc-based-on">Based on the starter template {{ visibleText(r.starter) }}</p>
						<div class="rb-uc-actions">
							<button
								v-if="r.t.based_on"
								type="button"
								class="rb-uc-btn rb-uc-primary"
								data-test="uc-open-starter"
								@click="openStarter(r.t.based_on)"
							>
								<Icon name="carbon:arrow-right" :size="12" />
								Open starter {{ visibleText(r.starter) }}
							</button>
							<button v-else type="button" class="rb-uc-btn rb-uc-primary" data-test="uc-use" @click="use(r.t)">
								<Icon name="carbon:arrow-right" :size="12" />
								Use template
							</button>
						</div>
						<p class="rb-uc-covers" data-test="uc-covers">{{ coversText(r.t.usecases.length) }}</p>
						<ul class="rb-uc-usecases" :aria-label="`Shuffle's use-cases ${visibleText(r.t.name)} covers`">
							<li v-for="(u, j) in r.t.usecases" :key="`${r.t.id}#${j}`" class="rb-uc-usecase" data-test="uc-usecase">
								<div class="rb-uc-uhead">
									<span class="rb-uc-uname"><bdi data-test="uc-usecase-name">{{ visibleText(u.name) }}</bdi></span>
									<span v-if="u.name_cut" class="rb-uc-cut" data-test="uc-cut" data-field="name">{{ cutNote("name", view.textLimits) }}</span>
									<span class="rb-uc-kinds" data-test="uc-kinds"><bdi>{{ visibleText(kindLabel(u.type)) }}</bdi> → <bdi>{{ visibleText(kindLabel(u.last)) }}</bdi></span>
									<span v-if="u.type_cut" class="rb-uc-cut" data-test="uc-cut" data-field="type">{{ cutNote("type", view.textLimits) }}</span>
									<span v-if="u.last_cut" class="rb-uc-cut" data-test="uc-cut" data-field="last">{{ cutNote("last", view.textLimits) }}</span>
								</div>
								<div class="rb-uc-meta">
									<span v-if="u.group">Group <bdi data-test="uc-usecase-group">{{ visibleText(u.group) }}</bdi></span>
									<span v-else data-test="uc-usecase-group-none">Group not given</span>
									<span v-if="u.group_cut" class="rb-uc-cut" data-test="uc-cut" data-field="group">{{ cutNote("group", view.textLimits) }}</span>
								</div>
								<template v-if="u.description">
									<button
										type="button"
										class="rb-uc-more"
										:aria-expanded="openDescs.has(`${r.t.id}#${j}`) ? 'true' : 'false'"
										data-test="uc-desc-toggle"
										@click="toggleDesc(`${r.t.id}#${j}`)"
									>
										{{ openDescs.has(`${r.t.id}#${j}`) ? "Hide Shuffle's description" : "Show Shuffle's description" }}
									</button>
									<p v-if="openDescs.has(`${r.t.id}#${j}`)" class="rb-uc-udesc" data-test="uc-usecase-desc">
										<bdi>{{ visibleText(u.description) }}</bdi>
									</p>
									<span v-if="u.description_cut" class="rb-uc-cut" data-test="uc-cut" data-field="description">{{ cutNote("description", view.textLimits) }}</span>
								</template>
							</li>
						</ul>
					</li>
				</ul>
				<p v-else-if="!loading && !view.templates.length" class="rb-uc-muted" data-test="uc-empty">{{ EMPTY_TEXT }}</p>

				<div v-if="shownNotOffered.length" class="rb-uc-not">
					<button
						type="button"
						class="rb-uc-more"
						:aria-expanded="notOfferedOpen ? 'true' : 'false'"
						:aria-controls="`${uid}-not`"
						data-test="uc-not-offered-toggle"
						@click="notOfferedOpen = !notOfferedOpen"
					>
						<Icon :name="notOfferedOpen ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="12" />
						Not offered ({{ shownNotOffered.length }})
					</button>
					<ul v-if="notOfferedOpen" :id="`${uid}-not`" class="rb-uc-usecases" data-test="uc-not-offered-list">
						<li v-for="(n, k) in shownNotOffered" :key="`n${k}`" class="rb-uc-usecase" data-test="uc-not-offered">
							<div class="rb-uc-uhead">
								<span class="rb-uc-uname"><bdi data-test="uc-not-offered-name">{{ visibleText(n.name) }}</bdi></span>
								<span v-if="n.name_cut" class="rb-uc-cut" data-test="uc-cut" data-field="name">{{ cutNote("name", view.textLimits) }}</span>
								<span class="rb-uc-kinds" data-test="uc-kinds"><bdi>{{ visibleText(kindLabel(n.type)) }}</bdi> → <bdi>{{ visibleText(kindLabel(n.last)) }}</bdi></span>
								<span v-if="n.type_cut" class="rb-uc-cut" data-test="uc-cut" data-field="type">{{ cutNote("type", view.textLimits) }}</span>
								<span v-if="n.last_cut" class="rb-uc-cut" data-test="uc-cut" data-field="last">{{ cutNote("last", view.textLimits) }}</span>
							</div>
							<div class="rb-uc-meta">
								<span v-if="n.group">Group <bdi>{{ visibleText(n.group) }}</bdi></span>
								<span v-else>Group not given</span>
								<span v-if="n.group_cut" class="rb-uc-cut" data-test="uc-cut" data-field="group">{{ cutNote("group", view.textLimits) }}</span>
							</div>
							<p class="rb-uc-reason" data-test="uc-reason">{{ visibleText(n.reason) }}</p>
							<button
								v-if="n.suggested_template"
								type="button"
								class="rb-uc-btn"
								data-test="uc-suggested"
								@click="openStarter(n.suggested_template)"
							>
								<Icon name="carbon:arrow-right" :size="12" />
								Open starter {{ visibleText(starterName(n.suggested_template, templates) ?? "template") }}
							</button>
						</li>
					</ul>
				</div>

				<p v-for="(line, j) in footer" :key="`f${j}`" class="rb-uc-note" data-test="uc-footer">{{ line }}</p>
				<p v-if="view.note" class="rb-uc-note" data-test="uc-note">{{ visibleText(view.note) }}</p>
				<!-- read the list again (the server's own 5-minute copy may answer); a failure keeps the list shown -->
				<div v-if="!failure && !loading" class="rb-uc-actions">
					<button type="button" class="rb-uc-btn" :aria-disabled="waitLeft > 0 ? 'true' : undefined" data-test="uc-reload" @click="retry">
						<Icon name="carbon:renew" :size="12" />
						Read again
					</button>
				</div>
			</template>
		</div>
	</section>
</template>

<script setup lang="ts">
import type { UsecasesEntry, UsecasesFailure, UsecasesView } from "./shuffleUsecases"
import type { ShuffleCategory, ShuffleUsecaseTemplate } from "@/types/playbooks.d"
// SB-27D: Shuffle's use-cases offered as starter templates, in the library's Templates tab. Shown only when one customer
// is picked (SH11's wording otherwise); read once opened (one GET of the server's route, never Shuffle itself) and kept
// per customer for the builder's session. A template copying a starter opens that starter; CoPilot's own case recipe
// is put on the canvas from its inline graph (never a /library read) and validated for the customer. Nothing is
// written, nothing launches. Every use-case string is Shuffle's: a text node through visibleText, inside <bdi>, never
// markup, never cut here (the server's `*_cut` says where CoPilot cut one).
import { computed, onBeforeUnmount, ref, useId, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { SHUFFLE_CUSTOMER_WHERE, shuffleShared } from "./catalog"
import { isCanceled } from "./shuffleDatastoreBrowse"
import {
	coversText,
	cutNote,
	EMPTY_TEXT,
	kindLabel,
	notOfferedMatches,
	REMEMBERED_SECONDS,
	REMEMBERED_TEXT,
	SOURCE_TAG,
	starterName,
	usecaseCache,
	usecaseChips,
	USECASES_FAILED_TEXT,
	usecasesFailure,
	usecasesFooter,
	usecasesView,
	usecaseTemplateMatches
} from "./shuffleUsecases"
import { visibleText } from "./untrustedText"
import { REQUEST_TIMEOUT_MS } from "./useCatalog"

const props = withDefaults(
	defineProps<{
		/** This customer's "any tool" categories as the catalogue already read them (SH10's fallback); null: unknown. */
		live?: readonly ShuffleCategory[] | null
		/** The library drawer's search: narrows the templates and the not-offered list as it narrows the starter rows. */
		search?: string | null
	}>(),
	{ live: null, search: null }
)

const { cat, templates, loadPlaybook, loadUsecaseTemplate, openRunInputs } = useBuilderContext()

const uid = `rb-uc-${useId()}`
const noCustomerText = `Pick a customer to see Shuffle's use-cases: ${SHUFFLE_CUSTOMER_WHERE}`
const open = ref(false)
const loading = ref(false)
const view = ref<UsecasesView | null>(null)
const blocked = ref<{ kind: string; text: string } | null>(null)
const failure = ref<UsecasesFailure | null>(null)
const openDescs = ref<Set<string>>(new Set())
const notOfferedOpen = ref(false)
const now = ref(Date.now())
const retryAt = ref<number | null>(null)
let gen = 0
let ctl: AbortController | null = null
let tick: ReturnType<typeof setInterval> | null = null

const cache = cat ? usecaseCache(cat) : null
const customer = computed<string | null>(() => cat?.shuffleCustomer?.value ?? null)
const waitLeft = computed(() => (retryAt.value === null ? 0 : Math.max(0, Math.ceil((retryAt.value - now.value) / 1000))))
const calm = computed(() => {
	const k = failure.value?.kind
	return k === "unconfirmed" || k === "rate_limited" || k === "unsupported"
})
/**
 * The server remembers this failure for 30 s: said only while that wait runs (a rate limit's own wait is its countdown);
 * once it is over a retry can get another answer, so the line goes.
 */
const remembered = computed(
	() => !!failure.value && failure.value.kind !== "rate_limited" && failure.value.holdSeconds === REMEMBERED_SECONDS && waitLeft.value > 0
)
/**
 * SB-1: the customer's catalogue status already says its org is shared and CoPilot won't use it: that text is the
 * section's block and nothing is asked (as the Shuffle library and the datastore browser do). An opt-in shared org
 * (still usable for apps) is asked: the server answers for use-case data itself.
 */
const catalogueBlock = computed<{ kind: string; text: string } | null>(() => {
	const state = cat?.sources?.value?.shuffle
	if (!customer.value || state?.customer !== customer.value) return null
	const shared = shuffleShared(state)
	return shared && !shared.usable ? { kind: "shared", text: shared.text } : null
})
/** What blocks the section: the server's refusal for this customer, else what the catalogue already says. */
const shownBlock = computed(() => blocked.value ?? catalogueBlock.value)
const matching = computed(() => (view.value?.templates ?? []).filter(t => usecaseTemplateMatches(t, props.search)))
const shownNotOffered = computed(() => (view.value?.notOffered ?? []).filter(n => notOfferedMatches(n, props.search)))
/** What the library search hides here ("" when it hides nothing). */
const searchNote = computed(() => {
	const v = view.value
	if (!v) return ""
	const hiddenT = v.templates.length - matching.value.length
	const hiddenN = v.notOffered.length - shownNotOffered.value.length
	if (hiddenT <= 0 && hiddenN <= 0) return ""
	const parts: string[] = []
	if (hiddenT > 0) parts.push(`${hiddenT} of ${v.templates.length} ${v.templates.length === 1 ? "template" : "templates"}`)
	if (hiddenN > 0) parts.push(`${hiddenN} of ${v.notOffered.length} not-offered ${v.notOffered.length === 1 ? "use-case" : "use-cases"}`)
	return `The search hides ${parts.join(" and ")}`
})
const rows = computed(() =>
	matching.value.map(t => {
		const { chips, missingTools } = usecaseChips(t, props.live)
		return { t, chips, missingTools, starter: starterName(t.based_on, templates?.value) ?? t.name }
	})
)
const footer = computed(() => (view.value ? usecasesFooter(view.value) : []))

// --- the wait before a retry can get another answer (a button waits; nothing is retried by itself) --------------------

function stopTick() {
	if (tick) clearInterval(tick)
	tick = null
}
function waitUntil(at: number) {
	now.value = Date.now()
	retryAt.value = at
	stopTick()
	tick = setInterval(() => {
		now.value = Date.now()
		if (waitLeft.value <= 0) stopTick()
	}, 1000)
}
function clearWait() {
	stopTick()
	retryAt.value = null
}

/** Shows what is kept for this customer (the list, the block or the last failure with its wait), else nothing. */
function restore(code: string | null) {
	const e = code ? cache?.get(code) : undefined
	view.value = e?.view ?? null
	blocked.value = e?.blocked ?? null
	failure.value = e?.failure ?? null
	clearWait()
	if (e?.retryAt && e.retryAt > Date.now()) waitUntil(e.retryAt)
	openDescs.value = new Set()
	notOfferedOpen.value = false
}
/** Nothing kept for this customer yet: the first open reads it. */
function unread(code: string): boolean {
	const e = cache?.get(code)
	return !e || (!e.view && !e.blocked && !e.failure)
}
function keep(code: string, entry: UsecasesEntry) {
	cache?.set(code, entry)
}

async function load(): Promise<void> {
	const code = customer.value
	if (!code || shownBlock.value || waitLeft.value > 0) return
	ctl?.abort()
	const c = new AbortController()
	ctl = c
	const g = ++gen
	loading.value = true
	failure.value = null
	try {
		const res = await Api.playbooks.shuffleUsecases(code, { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS, signal: c.signal })
		if (g !== gen || customer.value !== code) return
		const data: unknown = res?.data
		const parsed = usecasesView(data)
		// an answer that isn't one, or a 2xx that still says `success: false`: its message, as a retryable failure
		const body = data && typeof data === "object" ? (data as { success?: unknown; message?: unknown }) : null
		if (!parsed || body?.success === false) {
			const said = body?.message
			const f: UsecasesFailure = {
				kind: "failed",
				message: typeof said === "string" && said.trim() ? said : USECASES_FAILED_TEXT,
				retryable: true,
				holdSeconds: null,
				blocks: false
			}
			failure.value = f
			keep(code, { view: view.value ?? undefined, failure: f })
			return
		}
		view.value = parsed
		clearWait()
		keep(code, { view: parsed })
	} catch (err) {
		if (isCanceled(err) || g !== gen || customer.value !== code) return
		const f = usecasesFailure(err)
		if (f.blocks) {
			blocked.value = { kind: f.kind, text: f.message }
			view.value = null
			keep(code, { blocked: { kind: f.kind, text: f.message } })
			// every surface follows a shared org: the catalogue is read again unless its status already says so
			if (f.kind === "shared" && typeof cat?.reload === "function" && !shuffleShared(cat.sources?.value?.shuffle)) cat.reload("shuffle")
			return
		}
		failure.value = f
		let at: number | undefined
		if (f.holdSeconds !== null && f.holdSeconds > 0) {
			at = Date.now() + f.holdSeconds * 1000
			waitUntil(at)
		}
		keep(code, { view: view.value ?? undefined, failure: f, retryAt: at })
	} finally {
		if (g === gen) loading.value = false
	}
}

function toggle() {
	open.value = !open.value
	const code = customer.value
	if (open.value && code && !loading.value && unread(code)) load()
}
function retry() {
	if (loading.value || waitLeft.value > 0) return
	load()
}
function toggleDesc(key: string) {
	const next = new Set(openDescs.value)
	if (next.has(key)) next.delete(key)
	else next.add(key)
	openDescs.value = next
}
/** A starter template, by its own /library id (`template:<slug>`). */
function openStarter(id: string | null) {
	if (id) loadPlaybook(id)
}
/** CoPilot's own case recipe: its inline graph on the canvas, validated for this customer. */
function use(t: ShuffleUsecaseTemplate) {
	loadUsecaseTemplate(t, customer.value)
}

restore(customer.value)

// another customer: its own kept answer, read once the section is open
watch(customer, code => {
	ctl?.abort()
	ctl = null
	gen++
	loading.value = false
	restore(code)
	if (open.value && code && unread(code)) load()
})

onBeforeUnmount(() => {
	ctl?.abort()
	gen++
	stopTick()
})
</script>

<style scoped lang="scss">
.rb-uc {
	display: flex;
	flex-direction: column;
	gap: 6px;
	margin-top: 10px;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 10px;
	background: var(--rb-surface);
	min-width: 0;
}
.rb-uc-alone {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	gap: 6px;
	margin: 10px 0 0;
	min-width: 0;
}
.rb-uc-toggle {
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
.rb-uc-hint {
	font-size: 11.5px;
	font-weight: 500;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-uc-body {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
}
.rb-uc-text,
.rb-uc-note,
.rb-uc-muted,
.rb-uc-blocked,
.rb-uc-desc,
.rb-uc-udesc,
.rb-uc-reason,
.rb-uc-covers {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
	font-size: 12px;
	line-height: 1.45;
}
.rb-uc-note,
.rb-uc-muted,
.rb-uc-covers {
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-uc-desc,
.rb-uc-udesc {
	color: var(--rb-fg-2);
}
.rb-uc-blocked {
	color: var(--rb-ink-warning);
}
.rb-uc-list,
.rb-uc-usecases {
	display: flex;
	flex-direction: column;
	gap: 6px;
	margin: 0;
	padding: 0;
	list-style: none;
	min-width: 0;
}
.rb-uc-row {
	display: flex;
	flex-direction: column;
	gap: 4px;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	min-width: 0;
}
.rb-uc-head,
.rb-uc-uhead,
.rb-uc-meta,
.rb-uc-chips,
.rb-uc-actions {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-uc-meta {
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-uc-name {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 13px;
	font-weight: 600;
	color: var(--rb-fg);
}
.rb-uc-uname {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12px;
	font-weight: 600;
	color: var(--rb-fg);
}
.rb-uc-usecase {
	display: flex;
	flex-direction: column;
	gap: 3px;
	padding: 6px 8px;
	border-radius: 6px;
	background: var(--rb-sunken);
	min-width: 0;
}
.rb-uc-tag,
.rb-uc-kinds,
.rb-uc-chip {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	padding: 0 6px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-sunken);
	color: var(--rb-fg-2);
	font-size: 11px;
	font-weight: 600;
	line-height: 1.45;
	overflow-wrap: anywhere;
	min-width: 0;
}
.rb-uc-kinds {
	background: var(--rb-surface);
}
.rb-uc-tag {
	color: var(--rb-ink-primary);
}
.rb-uc-chip.missing,
.rb-uc-missing {
	color: var(--rb-ink-warning);
}
.rb-uc-missing {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11.5px;
	line-height: 1.4;
}
.rb-uc-cut {
	font-size: 11px;
	font-style: italic;
	color: var(--rb-ink-warning);
	overflow-wrap: anywhere;
}
.rb-uc-reason {
	color: var(--rb-fg);
}
.rb-uc-not {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
}
.rb-uc-more {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	align-self: flex-start;
	padding: 0;
	border: none;
	background: transparent;
	color: var(--rb-ink-primary);
	font-size: 11.5px;
	font-weight: 600;
	cursor: pointer;
	&:hover {
		text-decoration: underline;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
.rb-uc-failure {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	font-size: 12px;
	overflow-wrap: anywhere;
	&.error {
		color: var(--rb-ink-error);
	}
	&.calm {
		color: var(--rb-ink-warning);
	}
}
.rb-uc-sr {
	position: absolute;
	width: 1px;
	height: 1px;
	padding: 0;
	margin: -1px;
	border: 0;
	overflow: hidden; /* rb-clip: sr-only, hides no readable text (its one short sentence is announced, never shown) */
	clip: rect(0, 0, 0, 0);
}
.rb-uc-btn {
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
	text-align: left;
	overflow-wrap: anywhere;
	cursor: pointer;
	&:hover:not([aria-disabled="true"]) {
		border-color: var(--primary-color);
	}
	&[aria-disabled="true"] {
		cursor: default;
		opacity: 0.7;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-uc-primary {
	color: var(--rb-ink-primary);
}
.rb-uc-loading {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-uc-spin {
	animation: rb-uc-spin 1.2s linear infinite;
}
@keyframes rb-uc-spin {
	to {
		transform: rotate(360deg);
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-uc-spin {
		animation: none;
	}
}
</style>
