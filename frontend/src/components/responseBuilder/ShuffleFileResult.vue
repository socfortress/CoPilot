<template>
	<section v-if="view || fromName" class="rb-sfr" :aria-label="`Shuffle file read by ${label || 'this block'}`" data-test="sf-result">
		<div class="rb-sfr-head">
			<span class="rb-sfr-title">
				<Icon name="carbon:download" :size="13" />
				<span>Shuffle file</span>
			</span>
			<StatusChip v-if="view?.status" :view="view.status" data-test="sf-status" />
			<span v-if="view?.detailsTruncated" class="rb-sfr-tag" data-test="sf-details-truncated">{{ SHORTENED_TAG }}</span>
		</div>

		<!-- SB-26B: the Shuffle block of this run whose output gave the file id (shown on a failed read too) -->
		<p v-if="fromName" class="rb-sfr-note" data-test="sf-file-id-from">{{ FILE_ID_FROM_LABEL }}: <bdi>{{ visibleText(fromName) }}</bdi></p>

		<template v-if="view">
			<p v-if="view.notFound" class="rb-sfr-notice" role="status" data-test="sf-not-found">{{ view.notFound }}</p>

			<table v-if="view.rows.length" class="rb-sfr-details" data-test="sf-details">
				<tbody>
					<tr v-for="r in view.rows" :key="r.key" :data-key="r.key">
						<th scope="row">{{ r.label }}</th>
						<td>
							<code v-if="r.mono"><Breakable :text="r.value" mono /></code>
							<template v-else-if="r.utc">
								<time :datetime="r.utc" :title="`UTC ${r.utc}`">{{ r.value }}</time>
								<span class="rb-sfr-utc">UTC {{ r.utc }}</span>
							</template>
							<bdi v-else>{{ visibleText(r.value) }}</bdi>
						</td>
					</tr>
				</tbody>
			</table>

			<p v-if="view.runNote" class="rb-sfr-note" data-test="sf-run-note">{{ visibleText(view.runNote) }}</p>
			<p v-if="view.sizeMismatch" class="rb-sfr-warn" role="status" data-test="sf-size-mismatch">
				<Icon name="carbon:warning-alt" :size="12" />
				{{ view.sizeMismatch }}
			</p>

			<!-- a text file: its content as text only, whole (it scrolls inside), never markup -->
			<div v-if="text" class="rb-sfr-content" data-test="sf-text">
				<div class="rb-sfr-toolbar">
					<span class="rb-sfr-label">Content</span>
					<span v-if="text.encodingTag" class="rb-sfr-tag" data-test="sf-encoding">{{ text.encodingTag }}</span>
					<span v-if="matchesTag" class="rb-sfr-tag" :class="matchesTag.tone" data-test="sf-matches">{{ matchesTag.text }}</span>
					<button
						v-if="!text.empty"
						type="button"
						class="rb-sfr-btn"
						title="Copy the whole content"
						aria-label="Copy the whole content"
						data-test="sf-copy"
						@click="copy('content', text.text)"
					>
						<Icon name="carbon:copy" :size="12" />
						Copy
					</button>
					<span v-if="copied === 'content'" class="rb-sfr-copied" data-test="sf-copied">copied</span>
				</div>
				<p v-if="text.truncated" class="rb-sfr-banner" role="status" data-test="sf-truncated">{{ TRUNCATED_BANNER }}</p>
				<p v-if="text.lossy" class="rb-sfr-warn" data-test="sf-lossy">{{ LOSSY_NOTE }}</p>
				<p v-if="text.empty" class="rb-sfr-note" data-test="sf-empty">{{ EMPTY_FILE_TEXT }}</p>
				<pre v-else class="rb-sfr-pre" tabindex="0" :aria-label="`Content of the Shuffle file read by ${label || 'this block'}`" data-test="sf-content">{{ visibleText(text.text) }}</pre>
				<div v-if="view.sha256" class="rb-sfr-line" data-test="sf-text-sha256">
					SHA-256 (CoPilot) <code><Breakable :text="view.sha256" mono /></code>
					<button
						type="button"
						class="rb-sfr-btn"
						title="Copy the SHA-256 CoPilot computed"
						aria-label="Copy the SHA-256 CoPilot computed"
						data-test="sf-copy-text-sha256"
						@click="copy('sha256', view.sha256)"
					>
						<Icon name="carbon:copy" :size="12" />
					</button>
					<span v-if="copied === 'sha256'" class="rb-sfr-copied">copied</span>
				</div>
				<p class="rb-sfr-note" data-test="sf-untrusted">{{ UNTRUSTED_NOTE }}</p>
			</div>

			<!-- not text: its size and SHA-256 only -->
			<div v-else-if="binary" class="rb-sfr-content" data-test="sf-binary">
				<!-- the server's reason already says "Not readable as text": the heading isn't said twice -->
				<p class="rb-sfr-label" data-test="sf-binary-heading">{{ binary.reason === FILE_BINARY_NOTE ? CONTENT_LABEL : NOT_TEXT_HEADING }}</p>
				<p class="rb-sfr-note" data-test="sf-binary-reason">{{ visibleText(binary.reason) }}</p>
				<p v-if="binary.size" class="rb-sfr-line" data-test="sf-binary-size">
					Size <span :title="binary.size.exact">{{ binary.size.atLeast ? `at least ${binary.size.exact}` : binary.size.exact }}</span>
				</p>
				<p v-if="binary.partialRead" class="rb-sfr-note" data-test="sf-binary-partial">{{ binary.partialRead }}</p>
				<div v-if="binary.sha256" class="rb-sfr-line" data-test="sf-sha256">
					SHA-256 <code><Breakable :text="binary.sha256" mono /></code>
					<button
						type="button"
						class="rb-sfr-btn"
						title="Copy the SHA-256"
						aria-label="Copy the SHA-256"
						data-test="sf-copy-sha256"
						@click="copy('sha256', binary.sha256)"
					>
						<Icon name="carbon:copy" :size="12" />
					</button>
					<span v-if="copied === 'sha256'" class="rb-sfr-copied">copied</span>
				</div>
				<p v-else-if="binary.hashSkippedReason" class="rb-sfr-note" data-test="sf-hash-skipped">{{ visibleText(binary.hashSkippedReason) }}</p>
				<span v-if="matchesTag" class="rb-sfr-tag rb-sfr-self-start" :class="matchesTag.tone" data-test="sf-matches">{{ matchesTag.text }}</span>
			</div>

			<!-- not read (a file that is not active) -->
			<p v-else-if="unread" class="rb-sfr-note" data-test="sf-unread">{{ visibleText(unread.reason) }}</p>
		</template>
	</section>
</template>

<script setup lang="ts">
// SB-26D: what "Read a Shuffle file" returned, above the full result: the file's details, Shuffle's note about runs, a
// size Shuffle recorded wrong, and the content. A text file's content is shown whole in a box that scrolls inside,
// as a text node (mustache through visibleText: never markup, never Markdown, nothing cut here; the server says when
// it returned only the first 256 KB); a file that is not text shows only its size and SHA-256. Nothing is uploaded
// and Shuffle is never called from here. A failed block shows nothing: its error is ResultViewer's, said once. SB-26B:
// a read whose id a Shuffle block of the run gave names that block ("File id from"), a failed one included.
import type { FileContentView } from "./shuffleFiles"
import { computed, onBeforeUnmount, ref } from "vue"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"
import { writeClipboard } from "./clipboard"
import {
	CONTENT_LABEL,
	EMPTY_FILE_TEXT,
	FILE_BINARY_NOTE,
	FILE_ID_FROM_LABEL,
	fileIdFromOf,
	fileResultView,
	isFileReadResult,
	LOSSY_NOTE,
	NOT_TEXT_HEADING,
	SHA_DIFFERS_TEXT,
	SHA_MATCHES_TEXT,
	SHORTENED_TAG,
	TRUNCATED_BANNER,
	UNTRUSTED_NOTE
} from "./shuffleFiles"
import StatusChip from "./StatusChip.vue"
import { namespaceText, NS_SEP } from "./subplaybookRuns"
import { visibleText } from "./untrustedText"

const props = withDefaults(
	defineProps<{
		data: unknown
		status?: string | null
		label?: string
		/** SB-26B: the run's block names by id, to name the Shuffle block that gave the file id. */
		blockLabels?: Record<string, string>
	}>(),
	{ status: null, label: "", blockLabels: () => ({}) }
)

// a failed block (its error is ResultViewer's), a dry run, a skipped block (no `found`: Shuffle was never asked): nothing
const view = computed(() => (props.status === "error" || !isFileReadResult(props.data) ? null : fileResultView(props.data)))
/**
 * SB-26B: the name of the Shuffle block whose output gave the file id (its id when it has no name); null when typed. A
 * block inside an expanded sub-playbook (`sp/w`) reads as the run timeline names it: its Sub-playbook block's name, the
 * nested path, then the inner id (`Export › w`), built from the namespaced id, never a name the run wrote.
 */
const fromName = computed<string | null>(() => {
	const id = fileIdFromOf(props.data)
	if (!id) return null
	const labels = props.blockLabels
	const mine = Object.hasOwn(labels, id) && labels[id]
	if (mine) return mine
	const ns = namespaceText(id, labels)
	if (!ns) return id
	const leaf = id.split(NS_SEP).pop() || id
	return `${ns} › ${leaf}`
})
const text = computed<Extract<FileContentView, { kind: "text" }> | null>(() => {
	const c = view.value?.content
	return c && c.kind === "text" ? c : null
})
const binary = computed<Extract<FileContentView, { kind: "binary" }> | null>(() => {
	const c = view.value?.content
	return c && c.kind === "binary" ? c : null
})
const unread = computed<Extract<FileContentView, { kind: "unread" }> | null>(() => {
	const c = view.value?.content
	return c && c.kind === "unread" ? c : null
})
/** Whether CoPilot's SHA-256 matches Shuffle's record, as a word (never a colour alone); null when either is missing. */
const matchesTag = computed<{ text: string; tone: string } | null>(() => {
	const m = view.value?.matches
	if (m === true) return { text: SHA_MATCHES_TEXT, tone: "tone-success" }
	if (m === false) return { text: SHA_DIFFERS_TEXT, tone: "tone-warning" }
	return null
})

const copied = ref<string | null>(null)
let timer: ReturnType<typeof setTimeout> | null = null
async function copy(which: string, value: string) {
	if (!(await writeClipboard(value))) return
	copied.value = which
	if (timer) clearTimeout(timer)
	timer = setTimeout(() => {
		copied.value = null
	}, 1500)
}
onBeforeUnmount(() => {
	if (timer) clearTimeout(timer)
})
</script>

<style scoped lang="scss">
.rb-sfr {
	display: flex;
	flex-direction: column;
	gap: 6px;
	padding: 9px 11px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
	background: var(--rb-raise);
	min-width: 0;
	color: var(--rb-fg);
	font-size: 12px;
	overflow-wrap: anywhere;
}
.rb-sfr-head,
.rb-sfr-toolbar,
.rb-sfr-line {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	min-width: 0;
}
.rb-sfr-title {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	font-weight: 700;
}
.rb-sfr-details {
	border-collapse: collapse;
	width: 100%;
	min-width: 0;
	table-layout: fixed;
	th,
	td {
		padding: 3px 6px;
		border-bottom: 1px solid var(--rb-line);
		text-align: left;
		vertical-align: top;
		overflow-wrap: anywhere;
		font-size: 11.5px;
	}
	th {
		width: 34%;
		font-weight: 600;
		color: var(--rb-fg-2);
	}
	code {
		font-family: var(--font-family-mono);
		word-break: break-all;
	}
}
.rb-sfr-utc {
	display: block;
	color: var(--rb-fg-2);
	font-size: 11px;
}
.rb-sfr-content {
	display: flex;
	flex-direction: column;
	gap: 5px;
	min-width: 0;
}
.rb-sfr-label {
	margin: 0;
	font-size: 11.5px;
	font-weight: 700;
	color: var(--rb-fg);
}
.rb-sfr-note,
.rb-sfr-notice,
.rb-sfr-warn,
.rb-sfr-banner {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
	font-size: 11.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
.rb-sfr-notice {
	font-size: 12px;
	color: var(--rb-ink-warning);
}
.rb-sfr-warn {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	color: var(--rb-ink-warning);
}
.rb-sfr-banner {
	align-self: flex-start;
	padding: 1px 8px;
	border-radius: 6px;
	background: color-mix(in srgb, var(--primary-color) 14%, transparent);
	color: var(--rb-ink-primary);
	font-weight: 600;
}
.rb-sfr-pre {
	margin: 0;
	padding: 8px 10px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	color: var(--rb-fg);
	font-family: var(--font-family-mono);
	font-size: 11.5px;
	line-height: 1.5;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	word-break: break-word;
	max-height: 60vh; /* rb-cap: scrolls inside */
	overflow-y: auto;
	min-width: 0;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-sfr-line code {
	font-family: var(--font-family-mono);
	word-break: break-all;
}
.rb-sfr-tag {
	display: inline-flex;
	align-items: center;
	padding: 0 6px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	color: var(--rb-fg-2);
	font-size: 11px;
	font-weight: 600;
	line-height: 1.45;
	&.tone-success {
		color: var(--rb-ink-success);
	}
	&.tone-warning {
		color: var(--rb-ink-warning);
	}
}
.rb-sfr-self-start {
	align-self: flex-start;
}
.rb-sfr-copied {
	font-size: 11px;
	color: var(--rb-ink-success);
}
.rb-sfr-btn {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 1px 8px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	color: var(--rb-fg);
	font-size: 11.5px;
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
</style>
