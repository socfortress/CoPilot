<template>
	<section ref="root" class="rb-queue" aria-labelledby="rb-queue-title">
		<div class="rb-queue-inner">
			<header class="rb-queue-head">
				<h2 id="rb-queue-title" tabindex="-1">Approvals</h2>
				<p class="rb-queue-lede">
					Change actions waiting for a decision and prompts waiting for an answer, across runs. Approving or answering continues the
					run as you; every check of the run page applies.
				</p>
				<div class="rb-queue-bar">
					<div class="rb-queue-tabs" role="tablist" aria-label="Approvals">
						<button
							v-for="t in QUEUE_TABS"
							:id="`rb-queue-tab-${t.scope}`"
							:key="t.scope"
							type="button"
							role="tab"
							:tabindex="tab === t.scope ? 0 : -1"
							:aria-selected="tab === t.scope ? 'true' : 'false'"
							:aria-controls="tab === t.scope ? 'rb-queue-panel' : undefined"
							:data-test="`queue-tab-${t.scope}`"
							@click="tab = t.scope"
							@keydown="onTabKey"
						>
							{{ t.label }}
							<span v-if="t.scope === 'decidable' && badge" class="rb-queue-count" data-test="queue-badge">{{ badge }}</span>
							<!-- RB-9D: the prompts are counted apart, in words, never added to the approvals' count -->
							<span
								v-if="lists[t.scope].promptCount"
								class="rb-queue-count rb-queue-count--prompt"
								data-test="queue-prompt-count"
								:aria-label="promptBadgeLabel(lists[t.scope].promptCount, lists[t.scope].promptsTruncated)"
							>
								{{ promptCountText(lists[t.scope].promptCount, lists[t.scope].promptsTruncated) }}
							</span>
						</button>
					</div>
					<n-button size="small" secondary :loading="shown.loading" data-test="queue-refresh" @click="refresh(tab)">
						<template #icon><Icon name="carbon:renew" :size="14" /></template>
						Refresh
					</n-button>
					<span v-if="updated" class="rb-queue-updated">Updated {{ updated }}</span>
				</div>
			</header>

			<div id="rb-queue-panel" role="tabpanel" :aria-labelledby="`rb-queue-tab-${tab}`" class="rb-queue-panel">
				<p v-if="shown.error" class="rb-queue-error" role="alert" data-test="queue-error">
					<Icon name="carbon:warning-alt" :size="14" />
					<span>{{ shown.error }}</span>
					<n-button size="tiny" tertiary @click="refresh(tab)">Retry</n-button>
				</p>
				<!-- SBD-10: the server listed only the newest approvals (an empty list says it in its own line, below) -->
				<p v-if="shown.loaded && shown.truncated && shown.items.length" class="rb-queue-more" role="note" data-test="queue-truncated">
					<Icon name="carbon:information" :size="14" />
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
					<h3 id="rb-queue-prompts-title">{{ PROMPTS_TITLE }}</h3>
					<p class="rb-queue-lede">{{ PROMPTS_LEDE }}</p>
					<p v-if="shown.promptsTruncated" class="rb-queue-more" role="note" data-test="queue-prompts-truncated">
						<Icon name="carbon:information" :size="14" />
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
			</div>
		</div>
	</section>
</template>

<script setup lang="ts">
// The approvals queue view (D38, `?view=approvals`): every change action awaiting approval that the signed-in
// analyst may decide ("Waiting for me"), or that they requested ("I requested"), from R22's
// `GET /playbooks/approvals`. The list and its poll live in the builder (useApprovalsQueue, shared with the top
// bar's badge); each item renders the run page's own approval cards and decides through the existing routes.
import type { PlaybookApprovalScope } from "@/types/playbooks.d"
import { NButton } from "naive-ui"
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
import PromptQueueItem from "./PromptQueueItem.vue"

const { approvalsQueue } = useBuilderContext()
const { lists, tab, badge, refresh, decided } = approvalsQueue
const root = ref<HTMLElement | null>(null)

const shown = computed(() => lists[tab.value])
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
.rb-queue {
	overflow-y: auto;
	padding: 16px;
	color: var(--rb-fg);
	background: var(--rb-canvas);
}
.rb-queue-inner {
	max-width: 920px;
	margin: 0 auto;
	display: flex;
	flex-direction: column;
	gap: 14px;
}
.rb-queue-head {
	display: flex;
	flex-direction: column;
	gap: 6px;
	h2 {
		margin: 0;
		font-size: 18px;
		font-weight: 700;
		&:focus {
			outline: none;
		}
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 2px;
		}
	}
	.rb-queue-lede {
		margin: 0;
		font-size: 12.5px;
		line-height: 1.5;
		color: var(--rb-fg-2);
	}
}
.rb-queue-bar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px 12px;
	margin-top: 4px;
}
.rb-queue-tabs {
	display: inline-flex;
	flex-wrap: wrap;
	gap: 2px;
	padding: 2px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-sunken);
	button {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: 3px 10px;
		border: none;
		border-radius: 5px;
		background: transparent;
		color: var(--rb-fg-2);
		font-size: 12px;
		font-weight: 600;
		cursor: pointer;
		&[aria-selected="true"] {
			background: var(--rb-surface);
			color: var(--rb-fg);
			box-shadow: var(--rb-card-shadow);
		}
		&:hover:not([aria-selected="true"]) {
			color: var(--rb-fg);
			background: var(--rb-hover);
		}
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 1px;
		}
	}
}
.rb-queue-count {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 16px;
	padding: 0 5px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 700;
	font-variant-numeric: tabular-nums;
	color: var(--rb-ink-error);
	background: color-mix(in srgb, var(--error-color) 16%, transparent);
}
.rb-queue-updated {
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-queue-error {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	margin: 0 0 10px;
	padding: 8px 10px;
	border: 1px solid var(--error-color);
	border-radius: 8px;
	background: color-mix(in srgb, var(--error-color) 8%, transparent);
	font-size: 12px;
	color: var(--rb-ink-error);
	overflow-wrap: anywhere;
	span {
		min-width: 0;
		flex: 1 1 200px;
	}
}
.rb-queue-more {
	display: flex;
	align-items: flex-start;
	gap: 6px;
	margin: 0 0 10px;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	span {
		min-width: 0;
	}
}
.rb-queue-empty {
	margin: 0;
	padding: 20px 16px;
	border: 1px dashed var(--rb-line);
	border-radius: 10px;
	background: var(--rb-surface);
	font-size: 13px;
	line-height: 1.5;
	text-align: center;
	color: var(--rb-fg-2);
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
}
.rb-queue-count--prompt {
	color: var(--rb-ink-info);
	background: color-mix(in srgb, var(--info-color) 16%, transparent);
}
.rb-queue-prompts {
	display: flex;
	flex-direction: column;
	gap: 8px;
	margin-top: 18px;
	h3 {
		margin: 0;
		font-size: 14px;
		font-weight: 700;
		color: var(--rb-fg);
	}
	.rb-queue-lede {
		margin: 0;
		font-size: 12.5px;
		line-height: 1.5;
		color: var(--rb-fg-2);
	}
	.rb-queue-more {
		margin: 0;
	}
}
</style>
