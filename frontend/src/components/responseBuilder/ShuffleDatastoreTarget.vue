<template>
	<div class="rb-ds-target" role="group" :aria-label="title" data-test="shuffle-datastore-target">
		<div class="rb-ds-target-head" data-test="ds-title">
			<Icon name="carbon:trash-can" :size="12" />
			<span>{{ title }}</span>
		</div>
		<!-- SBD-5: a note (icon + words), never the muted "nothing here" line: there is no record to compare against -->
		<p v-if="view.unavailable" class="rb-ds-target-warn" role="note" data-test="ds-unavailable">
			<Icon name="carbon:warning-alt" :size="12" />
			<span>{{ SNAPSHOT_UNAVAILABLE_TEXT }}</span>
		</p>
		<dl v-else class="rb-ds-target-list">
			<dt>Key</dt>
			<dd data-test="ds-key"><code class="rb-ds-target-ident"><Breakable :text="view.key" mono /></code></dd>
			<dt>Category</dt>
			<dd data-test="ds-category"><code class="rb-ds-target-ident"><Breakable :text="view.category" mono /></code></dd>
			<dt>Stored value</dt>
			<dd>
				<DatastoreHiddenValue v-if="view.valueHidden" :reason="view.hiddenReason" />
				<p v-else-if="view.bytes === 0" class="rb-ds-target-none" data-test="ds-preview-empty">Empty value</p>
				<p v-else-if="!view.preview" class="rb-ds-target-none" data-test="ds-preview-none">No preview recorded</p>
				<pre v-else class="rb-ds-target-preview" data-test="ds-preview">{{ visibleText(view.preview) }}</pre>
				<p v-if="view.previewCaption" class="rb-ds-target-caption" data-test="ds-preview-caption">{{ view.previewCaption }}</p>
			</dd>
			<dt>Size</dt>
			<dd data-test="ds-size">{{ view.sizeText }}</dd>
			<dt>Last edited in Shuffle</dt>
			<dd data-test="ds-edited">
				<span v-if="view.edited" :title="view.edited.utc">{{ view.edited.local }}</span>
				<template v-else>{{ view.editedRaw ? visibleText(view.editedRaw) : NOT_RECORDED }}</template>
			</dd>
			<dt>Shuffle organization</dt>
			<dd data-test="ds-org">ref {{ visibleText(view.orgRef) }}</dd>
			<template v-if="view.capturedAt">
				<dt>Recorded at</dt>
				<dd data-test="ds-captured" :title="view.capturedAt.utc">{{ view.capturedAt.local }}</dd>
			</template>
		</dl>
		<p v-if="view.hiddenChars" class="rb-ds-target-warn" data-test="ds-hidden">
			<Icon name="carbon:warning-alt-filled" :size="12" />
			<span>{{ HIDDEN_CHARS_WARNING }}</span>
		</p>
	</div>
</template>

<script setup lang="ts">
// SB-5: what Approve deletes in the customer's Shuffle datastore, from the run's own record of the queued delete (its
// snapshot), never from the canvas: the key, the category, the scrubbed preview of the stored value (line breaks kept,
// nothing cut here; the record says when it holds only the first 500 characters), its size, when Shuffle last changed
// it and the organization's short reference. Every value is text through mustache, never markup; a field the record
// doesn't carry reads "not recorded", never as a fact. SB-10: a value the server hid (its key or category named like a
// secret) shows the "Value hidden" tag with the server's reason in place of the preview; its size stays in the Size row.
// SBD-5: a snapshot CoPilot couldn't read as it was queued says so, in place of a list of "not recorded" fields.
import type { ShuffleDatastoreView } from "./shuffle"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"
import DatastoreHiddenValue from "./DatastoreHiddenValue.vue"
import { NOT_RECORDED, SNAPSHOT_UNAVAILABLE_TEXT } from "./shuffle"
import { HIDDEN_CHARS_WARNING, visibleText } from "./untrustedText"

const props = defineProps<{ view: ShuffleDatastoreView }>()

const RECORDED_TITLE = "What Approve deletes in the Shuffle datastore (as recorded)"
// SBD-5: nothing was recorded for an unavailable snapshot, so its title never says "(as recorded)"
const UNRECORDED_TITLE = "What Approve deletes in the Shuffle datastore"
const title = computed(() => (props.view.unavailable ? UNRECORDED_TITLE : RECORDED_TITLE))
</script>

<style scoped lang="scss">
.rb-ds-target {
	margin: 10px 0 0;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	background: var(--rb-surface);
	overflow-wrap: anywhere;
	.rb-ds-target-head {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		font-size: 11.5px;
		font-weight: 600;
		color: var(--rb-ink-warning);
	}
	.rb-ds-target-list {
		display: grid;
		grid-template-columns: minmax(0, max-content) minmax(0, 1fr);
		gap: 3px 10px;
		margin: 6px 0 0;
		font-size: 12px;
		dt {
			min-width: 0;
			color: var(--rb-fg-2);
		}
		dd {
			margin: 0;
			min-width: 0;
			color: var(--rb-fg);
			white-space: pre-wrap;
		}
	}
	.rb-ds-target-ident {
		font-family: var(--rb-mono);
		font-size: 11.5px;
	}
	.rb-ds-target-preview {
		margin: 0;
		padding: 5px 7px;
		border: 1px solid var(--rb-line);
		border-radius: 6px;
		background: var(--rb-sunken);
		font-family: var(--rb-mono);
		font-size: 11.5px;
		line-height: 1.45;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
		color: var(--rb-fg);
	}
	.rb-ds-target-none,
	.rb-ds-target-caption {
		margin: 3px 0 0;
		font-size: 11.5px;
		color: var(--rb-fg-2);
	}
	.rb-ds-target-none {
		margin: 0;
	}
	.rb-ds-target-warn {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		margin: 6px 0 0;
		font-size: 11.5px;
		color: var(--rb-ink-warning);
	}
}
</style>
