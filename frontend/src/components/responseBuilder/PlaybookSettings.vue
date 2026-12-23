<template>
	<section class="rb-set" aria-label="Playbook settings">
		<div class="rbc-fld">
			<label class="rbc-lb" for="rb-set-name">Name</label>
			<n-input id="rb-set-name" v-model:value="pbName" size="small" :maxlength="120" placeholder="Untitled playbook" />
		</div>
		<div class="rbc-fld">
			<!-- RB-27D: the server's limit, counted while typing (beside the label, never over the text), so a Save is never
			     refused for it -->
			<div class="rb-set-lbrow">
				<label class="rbc-lb" for="rb-set-desc">Description</label>
				<span id="rb-set-desc-count" class="rb-set-count" data-testid="rb-set-desc-count">{{ (pbDescription || "").length }} / {{ limits.description_max }}</span>
			</div>
			<n-input
				id="rb-set-desc"
				v-model:value="pbDescription"
				type="textarea"
				size="small"
				:autosize="{ minRows: 2, maxRows: 6 }"
				:maxlength="limits.description_max"
				placeholder="What this playbook does"
				:input-props="{ 'aria-describedby': 'rb-set-desc-count' }"
			/>
			<p v-if="descWarning" class="rb-set-limit" role="status" data-testid="rb-set-desc-limit">{{ descWarning }}</p>
		</div>
		<!-- the scope and the tags share a row where the pane is wide enough for both -->
		<div class="rb-set-pair">
			<div class="rbc-fld rb-set-col">
				<label class="rbc-lb" for="rb-set-scope">{{ isAdmin ? "Scope" : "Customer" }}</label>
				<!-- RB-22: a long customer name wraps in a menu as wide as it needs, never cut -->
				<n-select
					id="rb-set-scope"
					v-bind="WIDE_SELECT"
					v-model:value="scopeModel"
					class="rb-wrap-trigger"
					size="small"
					filterable
					placeholder="Pick a customer"
					:disabled="sharedLocked"
					:options="sharedLocked ? sharedOnlyOption : scopeOptions"
				/>
			</div>
			<div class="rbc-fld rb-set-col">
				<span class="rbc-lb" :title="tagsHint">Tags</span>
				<n-dynamic-tags v-model:value="pbTags" size="small" :max="limits.tags_max" :input-props="{ maxlength: limits.tag_max }" />
			</div>
		</div>
		<p v-if="sharedLocked" class="rb-set-scope-note" data-testid="rb-set-shared-note">
			Shared with every customer. Only an admin can change a shared playbook or its scope: Save as copy saves
			your changes for a customer you pick.
		</p>
		<!-- the tags' limit: said once it is reached (the control then takes no more), and what a Save would refuse -->
		<span v-if="tagsFull" class="rb-set-hint">{{ tagsHint }}</span>
		<p v-if="tagWarning" class="rb-set-limit" role="status" data-testid="rb-set-tags-limit">{{ tagWarning }}</p>

		<!-- what the playbook is, read only: closed until opened (kept in the page, so a search of it still finds them) -->
		<div class="rb-set-more">
			<button
				type="button"
				class="rb-set-more-head"
				:aria-expanded="detailsOpen ? 'true' : 'false'"
				:aria-controls="detailsId"
				data-test="pb-details"
				@click="detailsOpen = !detailsOpen"
			>
				<Icon :name="detailsOpen ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
				<span>Details</span>
			</button>
			<div v-show="detailsOpen" :id="detailsId" class="rb-set-readonly">
				<div class="rbc-kv rb-set-ro-row">
					<span class="rb-set-ro-label">Source</span>
					<span class="rb-set-ro-val">{{ sourceLabelText }}</span>
				</div>
				<div class="rbc-kv rb-set-ro-row">
					<span class="rb-set-ro-label">Blocks</span>
					<span class="rb-set-ro-val">{{ nodes.length }}</span>
				</div>
				<div v-if="pbCreatedBy" class="rbc-kv rb-set-ro-row">
					<span class="rb-set-ro-label">Created by</span>
					<span class="rb-set-ro-val">{{ visibleText(pbCreatedBy) }}</span>
				</div>
				<div v-if="updatedText" class="rbc-kv rb-set-ro-row">
					<span class="rb-set-ro-label">Updated</span>
					<span class="rb-set-ro-val">{{ updatedText }}</span>
				</div>
				<div v-if="isSavedPlaybook" class="rbc-kv rb-set-ro-row">
					<span class="rb-set-ro-label">Used as a sub-playbook</span>
					<span class="rb-set-ro-val" data-testid="rb-set-used-by">{{ usedInText }}</span>
				</div>
				<p class="rb-set-note">
					Changes here are kept with the next Save. The name also appears in the top bar.
				</p>
			</div>
		</div>
	</section>
</template>

<script setup lang="ts">
// The playbook's settings (D18), in the right pane's Playbook tab (the Console look's board A3): editable name,
// description, scope and tags, then, behind "Details", the read-only facts (source, block count, created-by, updated)
// and how many saved playbooks use this one as a sub-playbook. All identity state comes from the builder context; the "used by" count is the server's used_by
// (D36: the number the library row and the delete confirmation show, so the three never disagree).
import { NDynamicTags, NInput, NSelect } from "naive-ui"
import { computed, onMounted, ref, useId } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { clockText } from "./blockView"
import { DEFAULT_FIELD_LIMITS, descriptionWarning, tagsWarning } from "./playbookLimits"
import { WIDE_SELECT } from "./selectMenu"
import { visibleText } from "./untrustedText"

const {
	pbName,
	pbDescription,
	pbTags,
	pbScope,
	pbStoredScope,
	isAdmin,
	scopeOptions,
	loadScopeCustomers,
	pbCreatedBy,
	pbUpdatedAt,
	pbUsedBy,
	defaultSaveScope,
	isSavedPlaybook,
	sourceLabelText,
	nodes,
	cat
} = useBuilderContext()

// RB-27D: the server's limits (served on /node-types) for the description and the tags, and what a Save would refuse
// in a playbook already over them (saved before the limits, or imported).
// A test's stub context may carry no catalogue: the defaults then.
const limits = computed(() => cat?.fieldLimits?.value ?? DEFAULT_FIELD_LIMITS)
const descWarning = computed(() => descriptionWarning(pbDescription.value || "", limits.value))
const tagWarning = computed(() => tagsWarning(pbTags.value, limits.value))
// The tags' limit in words: the label's tooltip, and a line under the field once no more tags fit
const tagsHint = computed(() => `At most ${limits.value.tags_max} tags of ${limits.value.tag_max} characters each.`)
const tagsFull = computed(() => (pbTags.value?.length ?? 0) >= limits.value.tags_max)
// The read-only facts sit behind "Details", closed until opened
const detailsOpen = ref(false)
const detailsId = `rb-set-details-${useId()}`

// D36: the context's scope options (Shared, "", only for an admin: R20 refuses it to anyone else). The select shows
// the scope the next Save uses: for an unsaved canvas with nothing picked, the Save-as modal's default (the customer
// in context; Shared for an admin without one); a non-admin with no customer sees "Pick a customer". An admin's
// Shared pick is kept as "" so the modal opens on Shared too. A non-admin looking at a STORED shared playbook can't
// change it in place, so the select is locked on Shared with a note pointing at Save as copy.
const sharedLocked = computed(() => !isAdmin.value && isSavedPlaybook.value && pbStoredScope.value === null)
const sharedOnlyOption = [{ label: "Shared (all customers)", value: "" }]
const scopeModel = computed({
	get: (): string | null => {
		if (sharedLocked.value) return ""
		const shown = pbScope.value === null && !isSavedPlaybook.value ? defaultSaveScope.value : pbScope.value
		return isAdmin.value ? (shown ?? "") : shown || null
	},
	set: (v: string | null) => {
		pbScope.value = isAdmin.value && v === "" ? "" : v || null
	}
})
// the scope select lists the caller's customers: read once the settings show
onMounted(() => loadScopeCustomers?.())

const updatedText = computed(() => {
	const c = clockText(pbUpdatedAt.value)
	return c ? c.local : ""
})

// "Used as a sub-playbook by N saved playbooks": the server's count (R20's used_by: disabled parents and parents in
// customers the caller can't see included), from the last load or save answer; "—" when it wasn't sent.
const usedInText = computed(() => {
	const n = pbUsedBy.value
	return n === null ? "—" : `${n} playbook${n === 1 ? "" : "s"}`
})
</script>

<style scoped lang="scss">
.rb-set {
	display: flex; flex-direction: column; gap: 12px; min-width: 0;
	/* the Console's filled field (28px, 13px, no border until hovered or focused) on naive's inputs and selects */
	:deep(.n-input),
	:deep(.n-base-selection) {
		--n-font-size: 13px !important;
		--n-border-radius: var(--rb-r) !important;
		--n-color: var(--rb-fill) !important;
		--n-color-focus: var(--rb-fill) !important;
		--n-color-active: var(--rb-fill) !important;
		--n-border: 1px solid transparent !important;
		--n-border-hover: 1px solid var(--rb-line) !important;
		--n-border-focus: 1px solid var(--primary-color) !important;
		--n-border-active: 1px solid var(--primary-color) !important;
		--n-box-shadow-focus: none !important;
		--n-box-shadow-active: none !important;
		--n-placeholder-color: var(--rb-fg-3) !important;
	}
}
.rb-set-lbrow { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.rb-set-count { font-size: 11px; line-height: 1.3; font-variant-numeric: tabular-nums; color: var(--rb-fg-3); }
/* the tags sit in a filled field, like the scope beside them */
.rb-set-col :deep(.n-dynamic-tags) {
	align-items: center;
	min-height: 28px;
	padding: 4px 6px;
	gap: 4px !important;
	border-radius: var(--rb-r);
	background: var(--rb-fill);
	.n-tag {
		--n-height: 20px !important;
		--n-font-size: 11px !important;
		--n-padding: 0 7px !important;
		--n-border: none !important;
		--n-border-radius: var(--rb-rs) !important;
		--n-color: var(--rb-fill) !important;
		--n-text-color: var(--rb-fg-2) !important;
		--n-close-size: 14px !important;
		--n-close-icon-size: 11px !important;
	}
	.n-button { --n-height: 20px !important; --n-padding: 0 6px !important; }
}
/* Scope and Tags side by side; each takes its own row where the pane is too narrow for two */
.rb-set-pair { display: flex; flex-wrap: wrap; gap: 12px 8px; min-width: 0; }
.rb-set-col { flex: 1 1 132px; }
.rb-set-more { min-width: 0; }
.rb-set-more-head {
	display: flex; align-items: center; gap: 6px; min-height: 22px; padding: 0; border: 0; background: none;
	color: var(--rb-fg-2); font: 600 12px/1.3 var(--font-family); text-align: left; cursor: pointer;
	&:hover { color: var(--rb-fg); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 2px; }
}
.rb-set-readonly { display: flex; flex-direction: column; padding-top: 4px; }
.rb-set .rb-set-ro-row { align-items: baseline; }
.rb-set-ro-label { font-size: 12px; color: var(--rb-fg-2); }
.rb-set-ro-val { font-size: 12px; font-weight: 600; color: var(--rb-fg); text-align: right; min-width: 0; overflow-wrap: anywhere; }
.rb-set-note { margin: 6px 0 0; font-size: 11px; line-height: 1.45; color: var(--rb-fg-3); overflow-wrap: anywhere; }
.rb-set-hint { font-size: 11px; line-height: 1.45; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-set-limit { margin: 0; font-size: 11px; line-height: 1.45; color: var(--rb-ink-warning); overflow-wrap: anywhere; }
.rb-set-scope-note { margin: 0; font-size: 11px; line-height: 1.45; color: var(--rb-fg-2); overflow-wrap: anywhere; }
</style>
