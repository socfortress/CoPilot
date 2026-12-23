<template>
	<section ref="root" class="rb-queue" aria-labelledby="rb-queue-title">
		<header class="rbc-hd rb-queue-head">
			<Icon name="carbon:checkmark-outline" :size="16" class="rb-queue-mark" />
			<h2 id="rb-queue-title" tabindex="-1" class="rbc-x">Approvals</h2>
			<!-- reads the shown list again; when it was last read is its tooltip, and the line at the list's end -->
			<DecisionButton
				small
				tone="q"
				icon="carbon:renew"
				:loading="shown.loading"
				:title="updated ? `Updated ${updated}` : undefined"
				data-test="queue-refresh"
				@click="refresh(tab)"
			>
				Refresh
			</DecisionButton>
			<!-- the panel's own close button (the editor passes it) -->
			<slot name="close" />
		</header>

		<div class="rbc-tabs rb-queue-tabs" role="tablist" aria-label="Approvals">
			<button
				v-for="t in QUEUE_TABS"
				:id="`rb-queue-tab-${t.scope}`"
				:key="t.scope"
				type="button"
				class="rbc-tab"
				role="tab"
				:tabindex="tab === t.scope ? 0 : -1"
				:aria-selected="tab === t.scope ? 'true' : 'false'"
				:aria-controls="tab === t.scope ? 'rb-queue-panel' : undefined"
				:data-test="`queue-tab-${t.scope}`"
				@click="tab = t.scope"
				@keydown="onTabKey"
			>
				{{ t.label }}
				<span v-if="t.scope === 'decidable' && badge" class="rbc-cnt" data-test="queue-badge">{{ badge }}</span>
				<!-- "I requested": how many of the caller's own requests are listed, once that list was read -->
				<span v-if="t.scope === 'mine' && mineCount" class="rbc-cnt rbc-cnt--n" data-test="queue-mine-count">{{ mineCount }}</span>
				<!-- RB-9D: the prompts are counted apart, in words, never added to the approvals' count -->
				<span
					v-if="lists[t.scope].promptCount"
					class="rbc-cnt rbc-cnt--n rb-queue-count--prompt"
					data-test="queue-prompt-count"
					:aria-label="promptBadgeLabel(lists[t.scope].promptCount, lists[t.scope].promptsTruncated)"
				>
					{{ promptCountText(lists[t.scope].promptCount, lists[t.scope].promptsTruncated) }}
				</span>
			</button>
		</div>

		<div id="rb-queue-panel" role="tabpanel" :aria-labelledby="`rb-queue-tab-${tab}`" class="rbc-pb rb-queue-panel">
			<p v-if="shown.error" class="rbc-al rbc-al--err rb-queue-error" role="alert" data-test="queue-error">
				<Icon name="carbon:warning-alt" :size="14" class="rbc-al-icon" />
				<span>{{ shown.error }}</span>
				<button type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" @click="refresh(tab)">Retry</button>
			</p>
			<!-- SBD-10: the server listed only the newest approvals (an empty list says it in its own line, below) -->
			<p v-if="shown.loaded && shown.truncated && shown.items.length" class="rbc-al rb-queue-more" role="note" data-test="queue-truncated">
				<Icon name="carbon:information" :size="14" class="rbc-al-icon" />
				<span>{{ QUEUE_TRUNCATED }}</span>
			</p>
			<p v-if="!shown.loaded && shown.loading" class="rb-queue-empty">Reading the approvals queue.</p>
			<p v-else-if="shown.loaded && !shown.items.length && !shown.error" class="rb-queue-empty" tabindex="-1" data-test="queue-empty">
				{{ approvalsEmptyText(shown, tab) }}
			</p>
			<div v-else class="rb-queue-list">
				<ApprovalsQueueItem
					v-for="item in shown.items"
					:key="`${tab}|${itemKey(item)}`"
					:item
					:scope="tab"
					:received-at="shown.receivedAt"
				/>
			</div>

			<!-- RB-9D: the open prompts, as their own cards below the approvals -->
			<section
				v-if="shown.prompts.length || shown.promptsTruncated"
				class="rb-queue-prompts"
				aria-labelledby="rb-queue-prompts-title"
				data-test="queue-prompts"
			>
				<h3 id="rb-queue-prompts-title" class="rbc-lb">{{ PROMPTS_TITLE }}</h3>
				<p v-if="shown.promptsTruncated" class="rbc-al rb-queue-more" role="note" data-test="queue-prompts-truncated">
					<Icon name="carbon:information" :size="14" class="rbc-al-icon" />
					<span>{{ PROMPTS_TRUNCATED }}</span>
				</p>
				<div class="rb-queue-list">
					<PromptQueueItem
						v-for="p in shown.prompts"
						:key="`${tab}|p|${itemKey(p)}`"
						:item="p"
						:scope="tab"
						:received-at="shown.receivedAt"
					/>
				</div>
			</section>

			<!-- the list is whole and something is on it: nothing else waits -->
			<p v-if="listEnd" class="rb-queue-end" data-test="queue-end">{{ listEnd }}</p>

			<!-- what the panel is and how a decision here runs; when the shown list was last read -->
			<footer class="rb-queue-foot">
				<p class="rb-queue-lede">
					Change actions waiting for a decision and prompts waiting for an answer, across runs. Approving or answering continues the
					run as you; every check of the run page applies.
				</p>
				<p v-if="shown.prompts.length || shown.promptsTruncated" class="rb-queue-prompts-lede">{{ PROMPTS_LEDE }}</p>
				<p v-if="updated" class="rb-queue-updated">Updated {{ updated }}</p>
			</footer>
		</div>
	</section>
</template>

<script setup lang="ts">
// The approvals queue view (D38, `?view=approvals`): every change action awaiting approval that the signed-in
// analyst may decide ("Waiting for me"), or that they requested ("I requested"), from R22's
// `GET /playbooks/approvals`. The list and its poll live in the builder (useApprovalsQueue, shared with the top
// bar's badge); each item renders the run page's own approval cards and decides through the existing routes.
// Drawn as the board's panel (A6): a title row with Refresh and the editor's close button (the `close` slot), the two
// lists as underlined tabs with their counts, then the items as cards; the panel's own words and when the list was
// last read close the list.
import type { PlaybookApprovalScope } from "@/types/playbooks.d"
import { computed, nextTick, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import {
	approvalsEmptyText,
	itemKey,
	promptBadgeLabel,
	promptCountText,
	PROMPTS_LEDE,
	PROMPTS_TITLE,
	PROMPTS_TRUNCATED,
	QUEUE_TABS,
	QUEUE_TRUNCATED
} from "./approvalsQueue"
import ApprovalsQueueItem from "./ApprovalsQueueItem.vue"
import { clockText } from "./blockView"
import DecisionButton from "./DecisionButton.vue"
import PromptQueueItem from "./PromptQueueItem.vue"

const { approvalsQueue } = useBuilderContext()
const { lists, tab, badge, refresh, decided } = approvalsQueue
const root = ref<HTMLElement | null>(null)

const shown = computed(() => lists[tab.value])
// "I requested": the caller's own requests listed, once that list was read ("N+" when the server listed only the newest)
const mineCount = computed(() => {
	const l = lists.mine
	if (!l.loaded || !l.items.length) return ""
	return `${l.items.length}${l.truncated ? "+" : ""}`
})
// the closing line of a list that is whole (nothing truncated, no error) and has approvals (without any, the empty
// line already says so)
const listEnd = computed(() => {
	const l = shown.value
	if (!l.loaded || l.error || l.truncated || l.promptsTruncated) return ""
	if (!l.items.length) return ""
	return tab.value === "decidable" ? "Nothing else is waiting for you." : "Nothing else you requested is waiting."
})
const updated = computed(() => {
	const l = shown.value
	if (!l.loaded || l.error) return ""
	return clockText(new Date(l.receivedAt).toISOString())?.local ?? ""
})

// The WAI-ARIA tabs pattern: only the selected tab is in the Tab order; the arrow keys, Home and End move focus and
// selection together.
function onTabKey(e: KeyboardEvent) {
	const scopes: PlaybookApprovalScope[] = QUEUE_TABS.map(t => t.scope)
	const at = scopes.indexOf(tab.value)
	let next: number | null = null
	if (e.key === "ArrowRight") next = (at + 1) % scopes.length
	else if (e.key === "ArrowLeft") next = (at - 1 + scopes.length) % scopes.length
	else if (e.key === "Home") next = 0
	else if (e.key === "End") next = scopes.length - 1
	if (next == null) return
	e.preventDefault()
	const scope = scopes[next]
	tab.value = scope
	void nextTick(() => root.value?.querySelector<HTMLElement>(`#rb-queue-tab-${scope}`)?.focus())
}

// A decided item leaves the list, and the button that held focus goes with it: focus moves to the item now in its
// place (else the last one), else the empty line, else the heading. Only when focus was lost, never stolen. RB-9D: an
// answered prompt looks among the prompts first, then the approvals.
watch(decided, d => {
	if (!d) return
	void nextTick(() => {
		const el = root.value
		if (!el || typeof document === "undefined") return
		const active = document.activeElement
		if (active && active !== document.body && active.isConnected) return
		const own = d.list === "prompts" ? ".rb-qp" : ".rb-qi"
		const other = d.list === "prompts" ? ".rb-qi" : ".rb-qp"
		const items = [...el.querySelectorAll<HTMLElement>(own)]
		const others = [...el.querySelectorAll<HTMLElement>(other)]
		const target =
			(items.length ? items[Math.min(Math.max(d.index, 0), items.length - 1)] : null) ??
			(others.length ? others[others.length - 1] : null) ??
			el.querySelector<HTMLElement>("[data-test='queue-empty']") ??
			el.querySelector<HTMLElement>("#rb-queue-title")
		target?.focus()
	})
})
</script>

<style scoped lang="scss">
// the panel fills the drawer: its title row and tabs stay, the list scrolls
.rb-queue {
	display: flex;
	flex-direction: column;
	flex: 1 1 auto;
	min-height: 0;
	min-width: 0;
	color: var(--rb-fg);
	font-size: 13px;
	line-height: 1.35;
}
.rb-queue-head {
	h2 {
		margin: 0;
		font: inherit;
		&:focus {
			outline: none;
		}
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 2px;
		}
	}
}
.rb-queue-mark {
	flex: none;
	color: var(--rb-ink-primary);
}
.rb-queue-panel {
	flex: 1 1 auto;
	overflow-y: auto;
	scrollbar-width: thin;
	scrollbar-color: var(--rb-line) transparent;
}
.rb-queue-error,
.rb-queue-more {
	margin: 0;
	align-items: flex-start;
	font-size: 12px;
	overflow-wrap: anywhere;
	span {
		flex: 1 1 0;
		min-width: 0;
	}
}
.rb-queue-error {
	flex-wrap: wrap;
}
.rb-queue-empty,
.rb-queue-end {
	margin: 0;
	font-size: 12px;
	line-height: 1.45;
	text-align: center;
	color: var(--rb-fg-3);
	overflow-wrap: anywhere;
	&:focus {
		outline: none;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
.rb-queue-list {
	display: flex;
	flex-direction: column;
	gap: 12px;
	min-width: 0;
}
.rb-queue-prompts {
	display: flex;
	flex-direction: column;
	gap: 8px;
	min-width: 0;
	h3 {
		margin: 0;
	}
}
.rb-queue-foot {
	display: flex;
	flex-direction: column;
	gap: 4px;
	margin-top: auto;
	padding-top: 10px;
	border-top: 1px solid var(--rb-hair);
	p {
		margin: 0;
		font-size: 11px;
		line-height: 1.45;
		color: var(--rb-fg-3);
		overflow-wrap: anywhere;
	}
}
</style>
