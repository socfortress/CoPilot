<template>
	<n-drawer v-model:show="settingsOpen" :width="drawerWidth" placement="right" content-class="rb-scope">
		<n-drawer-content title="Playbook settings" closable>
			<div class="rb-set-field">
				<label class="rb-set-label" for="rb-set-name">Name</label>
				<n-input id="rb-set-name" v-model:value="pbName" size="small" :maxlength="120" placeholder="Untitled playbook" />
			</div>
			<div class="rb-set-field">
				<label class="rb-set-label" for="rb-set-desc">Description</label>
				<!-- RB-27D: the server's limit, counted while typing, so a Save is never refused for it -->
				<n-input
					id="rb-set-desc"
					v-model:value="pbDescription"
					type="textarea"
					size="small"
					:autosize="{ minRows: 2, maxRows: 6 }"
					:maxlength="limits.description_max"
					show-count
					placeholder="What this playbook does"
				/>
				<p v-if="descWarning" class="rb-set-limit" role="status" data-testid="rb-set-desc-limit">{{ descWarning }}</p>
			</div>
			<div class="rb-set-field">
				<span class="rb-set-label">Tags</span>
				<n-dynamic-tags v-model:value="pbTags" :max="limits.tags_max" :input-props="{ maxlength: limits.tag_max }" />
				<span class="rb-set-hint">At most {{ limits.tags_max }} tags of {{ limits.tag_max }} characters each.</span>
				<p v-if="tagWarning" class="rb-set-limit" role="status" data-testid="rb-set-tags-limit">{{ tagWarning }}</p>
			</div>
			<div class="rb-set-field">
				<label class="rb-set-label" for="rb-set-scope">{{ isAdmin ? "Scope" : "Customer" }}</label>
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
				<p v-if="sharedLocked" class="rb-set-scope-note" data-testid="rb-set-shared-note">
					Shared with every customer. Only an admin can change a shared playbook or its scope: Save as copy saves
					your changes for a customer you pick.
				</p>
			</div>

			<div class="rb-set-readonly">
				<div class="rb-set-ro-row">
					<span class="rb-set-ro-label">Source</span>
					<span class="rb-set-ro-val">{{ sourceLabelText }}</span>
				</div>
				<div class="rb-set-ro-row">
					<span class="rb-set-ro-label">Blocks</span>
					<span class="rb-set-ro-val">{{ nodes.length }}</span>
				</div>
				<div v-if="pbCreatedBy" class="rb-set-ro-row">
					<span class="rb-set-ro-label">Created by</span>
					<span class="rb-set-ro-val">{{ visibleText(pbCreatedBy) }}</span>
				</div>
				<div v-if="updatedText" class="rb-set-ro-row">
					<span class="rb-set-ro-label">Updated</span>
					<span class="rb-set-ro-val">{{ updatedText }}</span>
				</div>
				<div v-if="isSavedPlaybook" class="rb-set-ro-row">
					<span class="rb-set-ro-label">Used as a sub-playbook</span>
					<span class="rb-set-ro-val" data-testid="rb-set-used-by">{{ usedInText }}</span>
				</div>
			</div>

			<p class="rb-set-note">
				Changes here are kept with the next Save. The name also appears in the top bar.
			</p>
		</n-drawer-content>
	</n-drawer>
</template>

<script setup lang="ts">
// The playbook settings drawer (D18), behind the top bar's gear: editable name, description, tags and scope,
// plus read-only facts (source, block count, created-by, updated) and how many saved playbooks use this one as a
// sub-playbook. All identity state comes from the builder context; the "used by" count is the server's used_by
// (D36: the number the library row and the delete confirmation show, so the three never disagree).
import { useWindowSize } from "@vueuse/core"
import { NDrawer, NDrawerContent, NDynamicTags, NInput, NSelect } from "naive-ui"
import { computed, watch } from "vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { clockText } from "./blockView"
import { DEFAULT_FIELD_LIMITS, descriptionWarning, tagsWarning } from "./playbookLimits"
import { WIDE_SELECT } from "./selectMenu"
import { visibleText } from "./untrustedText"

const {
	settingsOpen,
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

const { width: viewportWidth } = useWindowSize()
const drawerWidth = computed(() => Math.min(480, Math.round(viewportWidth.value * 0.92)))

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
watch(settingsOpen, open => {
	if (open) loadScopeCustomers()
})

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
.rb-set-field { display: flex; flex-direction: column; gap: 5px; margin-bottom: 14px; }
.rb-set-label { font-size: 12px; font-weight: 600; color: var(--rb-fg-2); }
.rb-set-readonly {
	display: flex; flex-direction: column; gap: 6px; margin-top: 6px; padding-top: 12px; border-top: 1px solid var(--rb-line);
}
.rb-set-ro-row { display: flex; align-items: baseline; gap: 10px; justify-content: space-between; }
.rb-set-ro-label { font-size: 12px; color: var(--rb-fg-2); }
.rb-set-ro-val { font-size: 12.5px; font-weight: 600; color: var(--rb-fg); text-align: right; min-width: 0; overflow-wrap: anywhere; }
.rb-set-note { margin-top: 14px; font-size: 11.5px; line-height: 1.5; color: var(--rb-fg-3); overflow-wrap: anywhere; }
.rb-set-hint { font-size: 11.5px; line-height: 1.45; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-set-limit { margin: 2px 0 0; font-size: 11.5px; line-height: 1.45; color: var(--rb-ink-warning); overflow-wrap: anywhere; }
.rb-set-scope-note { margin: 6px 0 0; font-size: 11.5px; line-height: 1.45; color: var(--rb-fg-2); overflow-wrap: anywhere; }
</style>
