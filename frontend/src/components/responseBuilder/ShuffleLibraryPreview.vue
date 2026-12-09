<template>
	<div class="rb-shp" data-test="shuffle-library-preview">
		<p v-if="state.loading" class="rb-shp-line" role="status" data-test="shuffle-library-preview-loading">
			<Icon name="carbon:circle-dash" :size="12" class="rb-shp-spin" />
			Loading actions
		</p>
		<!-- SB-1: this customer's Shuffle organization is shared with another customer: the server's fixed text, no retry -->
		<p v-else-if="state.shared" class="rb-shp-line" role="status" data-test="shuffle-library-preview-shared">
			<Icon name="carbon:information" :size="12" />
			{{ visibleText(state.shared) }}
		</p>
		<div v-else-if="state.error" class="rb-shp-error" role="alert" data-test="shuffle-library-preview-error">
			<span>Couldn't read this app's actions: {{ visibleText(state.error) }}</span>
			<button type="button" class="rb-shp-btn" data-test="shuffle-library-preview-retry" @click="emit('retry')">
				<Icon name="carbon:renew" :size="12" />
				Try again
			</button>
		</div>
		<template v-else-if="state.preview">
			<p class="rb-shp-note" data-test="shuffle-library-risk-note">
				<Icon name="carbon:information" :size="12" />
				<span>{{ installed && actionsUnread ? ACTIONS_NOT_LOADED : installed ? INSTALLED_RISK_TEXT : visibleText(state.preview.riskNote) }}</span>
			</p>
			<!-- SBD-9: the app's categories and whether it needs a credential, before it is activated -->
			<p v-if="state.preview.categories.length" class="rb-shp-line" data-test="shuffle-library-preview-categories">
				{{ PREVIEW_CATEGORIES_LABEL }}: {{ visibleText(state.preview.categories.join(", ")) }}
			</p>
			<p v-if="state.preview.credentialRequired !== null" class="rb-shp-line" data-test="shuffle-library-credential">
				<Icon :name="state.preview.credentialRequired ? 'carbon:locked' : 'carbon:information'" :size="12" />
				<span>{{ state.preview.credentialRequired ? PREVIEW_CREDENTIAL_REQUIRED : PREVIEW_NO_CREDENTIAL }}</span>
			</p>
			<ul v-if="state.preview.actions.length" class="rb-shp-actions" data-test="shuffle-library-actions">
				<li v-for="(a, i) in state.preview.actions" :key="`${i}:${a.name}`" class="rb-shp-action" data-test="shuffle-library-action">
					<div class="rb-shp-head">
						<span class="rb-shp-label">{{ visibleText(a.label) }}</span>
						<code v-if="a.label !== a.name" class="rb-shp-name">{{ visibleText(a.name) }}</code>
						<span v-if="a.excluded" class="rb-shp-excluded" data-test="shuffle-library-excluded">{{ visibleText(excludedTag(a.excludedReason)) }}</span>
					</div>
					<p v-if="a.description" class="rb-shp-desc">{{ visibleText(a.description) }}</p>
					<p class="rb-shp-params" data-test="shuffle-library-params">{{ paramsText(a) }}</p>
					<template v-if="a.destinationInputs.length">
						<p class="rb-shp-dest" data-test="shuffle-library-dest">
							{{ PREVIEW_DEST_LABEL }}: {{ visibleText(a.destinationInputs.join(", ")) }}
						</p>
						<!-- visible, not only a hover title: keyboard, touch and screen-reader users read it too -->
						<p class="rb-shp-dest-hint" data-test="shuffle-library-dest-hint">{{ PREVIEW_DEST_HINT }}</p>
					</template>
					<p v-if="a.parametersTruncated" class="rb-shp-more">Shuffle lists more inputs than shown</p>
				</li>
			</ul>
			<p v-else class="rb-shp-line" data-test="shuffle-library-no-actions">This app lists no actions</p>
			<p v-if="state.preview.actionsTruncated" class="rb-shp-more" data-test="shuffle-library-actions-truncated">This app has more actions than listed</p>
		</template>
	</div>
</template>

<script setup lang="ts">
// SH9: one Shuffle library app's actions, shown inline under its row before the app is activated: each action's
// label, raw name, whole description, required inputs (names only), and an "Excluded" tag for the ones CoPilot never
// offers. Every string is Shuffle's: a text node through visibleText, never markup.
import type { LibraryActionView, LibraryPreview } from "./shuffleLibrary"
import Icon from "@/components/common/Icon.vue"
import { ACTIONS_NOT_LOADED } from "./shuffleCategories"
import {
	excludedTag,
	INSTALLED_RISK_TEXT,
	PREVIEW_CATEGORIES_LABEL,
	PREVIEW_CREDENTIAL_REQUIRED,
	PREVIEW_DEST_HINT,
	PREVIEW_DEST_LABEL,
	PREVIEW_NO_CREDENTIAL
} from "./shuffleLibrary"
import { visibleText } from "./untrustedText"

// `installed`: the app is in this customer's Shuffle now (the row's own state), so the risk note points to the catalogue
// `state.shared` (SB-1): the org is shared with another customer, so the actions aren't read (the server's fixed text)
defineProps<{
	state: { loading: boolean; error: string | null; preview: LibraryPreview | null; shared?: string | null }
	installed?: boolean
	/** SB-25D: the installed app's actions weren't read by the catalogue (the org has more apps than CoPilot reads). */
	actionsUnread?: boolean
}>()
const emit = defineEmits<{ (e: "retry"): void }>()

/** "Required inputs: host_id · 2 optional", or "No required inputs"; input names are Shuffle's (visibleText). */
function paramsText(a: LibraryActionView): string {
	const head = a.required.length ? `Required inputs: ${visibleText(a.required.join(", "))}` : "No required inputs"
	return a.optionalCount > 0 ? `${head} · ${a.optionalCount.toLocaleString()} optional` : head
}
</script>

<style scoped lang="scss">
.rb-shp {
	display: flex;
	flex-direction: column;
	gap: 6px;
	padding: 8px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	background: var(--rb-sunken);
	min-width: 0;
}
.rb-shp-line,
.rb-shp-note,
.rb-shp-desc,
.rb-shp-params,
.rb-shp-dest,
.rb-shp-dest-hint,
.rb-shp-more,
.rb-shp-error {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
	font-size: 12px;
	line-height: 1.45;
}
.rb-shp-line,
.rb-shp-note {
	display: flex;
	align-items: flex-start;
	gap: 5px;
	color: var(--rb-fg-2);
}
.rb-shp-note {
	color: var(--rb-ink-info);
}
.rb-shp-error {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	color: var(--rb-ink-error);
}
.rb-shp-actions {
	display: flex;
	flex-direction: column;
	gap: 6px;
	margin: 0;
	padding: 0;
	list-style: none;
	min-width: 0;
}
.rb-shp-action {
	display: flex;
	flex-direction: column;
	gap: 3px;
	padding: 6px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-surface);
	min-width: 0;
}
.rb-shp-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 3px 8px;
	min-width: 0;
}
.rb-shp-label {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12.5px;
	font-weight: 700;
	color: var(--rb-fg);
}
.rb-shp-name {
	min-width: 0;
	overflow-wrap: anywhere;
	font-family: var(--rb-mono);
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-shp-excluded {
	display: inline-flex;
	align-items: center;
	padding: 1px 7px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	overflow-wrap: anywhere;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
}
.rb-shp-desc,
.rb-shp-params {
	color: var(--rb-fg-2);
}
.rb-shp-more {
	color: var(--rb-fg-2);
	font-style: italic;
}
.rb-shp-dest {
	color: var(--rb-ink-warning);
}
.rb-shp-dest-hint {
	color: var(--rb-fg-2);
}
.rb-shp-btn {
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
	cursor: pointer;
	&:hover {
		border-color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-shp-spin {
	animation: rb-shp-spin 1.2s linear infinite;
}
@keyframes rb-shp-spin {
	to {
		transform: rotate(360deg);
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-shp-spin {
		animation: none;
	}
}
</style>
