<template>
	<div class="flex flex-col gap-4" data-testid="deploy-review">
		<div class="flex flex-col gap-1 text-sm">
			<div class="font-semibold" data-testid="deploy-review-summary">{{ summary }}</div>
			<div class="text-secondary text-xs">{{ readText }}</div>
			<div :class="compatibilityClass" data-testid="deploy-review-compatibility">
				{{ preview.compatibility.note }}
			</div>
		</div>

		<n-alert
			v-if="preview.blockers.length"
			type="error"
			:bordered="false"
			title="This deploy is blocked"
			data-testid="deploy-review-blockers"
		>
			<ul class="list-disc pl-4">
				<li v-for="blocker of preview.blockers" :key="blocker">{{ blocker }}</li>
			</ul>
		</n-alert>
		<n-alert v-if="preview.warnings.length" type="warning" :bordered="false" data-testid="deploy-review-warnings">
			<ul class="list-disc pl-4">
				<li v-for="warning of preview.warnings" :key="warning">{{ warning }}</li>
			</ul>
		</n-alert>

		<section>
			<div class="mb-2 font-semibold">Files</div>
			<div class="divide-border border-border flex flex-col divide-y rounded border">
				<div
					v-for="file of preview.files"
					:key="file.dir + file.name"
					class="flex flex-col gap-1 px-3 py-2"
					:data-testid="`deploy-file-${file.name}`"
				>
					<div class="flex flex-col gap-2 sm:flex-row sm:items-start sm:gap-3">
						<div class="min-w-0 grow">
							<div class="font-mono text-sm break-all">{{ file.dir }}/{{ file.name }}</div>
							<div class="text-secondary text-xs">{{ fileLine(file) }}</div>
						</div>
						<div class="flex shrink-0 items-center gap-2">
							<n-tag size="small" :bordered="false" :type="FILE_ACTIONS[file.action].tone">
								{{ FILE_ACTIONS[file.action].label }}
							</n-tag>
							<n-button v-if="file.diff" size="tiny" secondary @click="toggleDiff(file.name)">
								{{ openDiffs.has(file.name) ? "Hide diff" : "Diff" }}
							</n-button>
						</div>
					</div>
					<div v-if="file.diff_truncated && !file.diff" class="text-warning text-xs">
						This review has no room left for its diff; open the pack under SOCFortress packs to read it.
					</div>
					<template v-if="file.diff && openDiffs.has(file.name)">
						<div class="text-secondary text-xs">
							Lines marked − are the manager's copy, lines marked + the release's.
						</div>
						<div
							class="max-h-80 overflow-auto rounded font-mono text-xs whitespace-pre"
							:data-testid="`deploy-diff-${file.name}`"
						>
							<div v-for="(line, i) of diffLines(file.diff)" :key="i" :class="DIFF_LINE_CLASS[line.kind]">
								{{ line.text || " " }}
							</div>
						</div>
						<div v-if="file.diff_truncated" class="text-warning text-xs">The diff is cut.</div>
					</template>
				</div>
			</div>
		</section>

		<section v-if="preview.conflicts.length" data-testid="deploy-review-conflicts">
			<div class="mb-2 font-semibold">Rule IDs defined twice</div>
			<ul class="flex flex-col gap-1 text-sm">
				<li v-for="(c, i) of preview.conflicts" :key="i">{{ conflictText(c) }}</li>
			</ul>
		</section>

		<section v-if="preview.parents.length" data-testid="deploy-review-parents">
			<div class="mb-2 font-semibold">Parents that wouldn't be loaded</div>
			<ul class="flex flex-col gap-2 text-sm">
				<li v-for="(p, i) of preview.parents" :key="i" class="flex flex-col gap-1">
					<span :class="p.blocks ? 'text-error' : ''">{{ parentText(p) }}</span>
					<span v-if="p.provided_by.length">
						<n-button size="tiny" secondary @click="emit('addPacks', p.provided_by)">
							{{ addPacksText(p.provided_by) }}
						</n-button>
					</span>
				</li>
			</ul>
		</section>

		<section v-if="preview.silences.length" data-testid="deploy-review-silences">
			<div class="mb-1 font-semibold">Rules that hide events</div>
			<div class="text-secondary mb-2 text-xs">
				Read these before deploying: each stops alerts another rule would raise.
			</div>
			<ul class="flex flex-col gap-1 text-sm">
				<li v-for="(s, i) of preview.silences" :key="i">
					{{ silenceText(s) }}
					<span v-if="s.description" class="text-secondary">{{ s.description }}</span>
				</li>
			</ul>
		</section>

		<section v-if="preview.high_level.length" data-testid="deploy-review-high-level">
			<div class="mb-2 font-semibold">New rules at level 12 or more</div>
			<ul class="flex flex-col gap-1 text-sm">
				<li v-for="r of preview.high_level" :key="r.rule_id">
					{{ highLevelText(r) }}
					<span v-if="r.description" class="text-secondary">{{ r.description }}</span>
				</li>
			</ul>
		</section>

		<section v-if="preview.lists.length" data-testid="deploy-review-lists">
			<div class="mb-2 font-semibold">CDB lists the rules read</div>
			<ul class="flex flex-col gap-1 text-sm">
				<li v-for="list of preview.lists" :key="list.path">{{ listText(list) }}</li>
			</ul>
		</section>

		<section v-if="prerequisites.length" data-testid="deploy-review-prerequisites">
			<div class="mb-2 font-semibold">Before the packs fire</div>
			<div class="flex flex-col gap-3">
				<div v-for="(item, i) of prerequisites" :key="i" class="flex flex-col gap-2 text-sm">
					<div>
						<n-tag size="tiny" :bordered="false">{{ item.pack }}</n-tag>
						<span class="ml-2 whitespace-pre-wrap">{{ item.text }}</span>
					</div>
					<pre v-if="item.snippet" class="bg-secondary max-h-60 overflow-auto rounded p-2 text-xs">{{
						item.snippet
					}}</pre>
				</div>
			</div>
		</section>

		<div v-if="levelsText" class="text-secondary text-xs">{{ levelsText }}</div>
	</div>
</template>

<script setup lang="ts">
import type { DiffLineKind } from "./packs"
import type { DeployPreview, FilePlan, HighLevelRule, ListCheck, RuleConflict } from "@/types/wazuh-rule-packs"
import { NAlert, NButton, NTag } from "naive-ui"
import { computed, ref } from "vue"
import { useSettingsStore } from "@/stores/settings"
import { formatDate } from "@/utils/format"
import { changesText, FILE_ACTIONS, fileActionNote, parentText, plural, silenceText } from "./deploy"
import { diffLines, fileContents } from "./packs"

const props = defineProps<{ preview: DeployPreview }>()
const emit = defineEmits<{ (e: "addPacks", packs: string[]): void }>()

const DIFF_LINE_CLASS: Record<DiffLineKind, string> = {
	added: "bg-success/10 text-success",
	removed: "bg-error/10 text-error",
	hunk: "text-info",
	header: "text-secondary",
	same: ""
}

const dFormats = useSettingsStore().dateFormat
const openDiffs = ref(new Set<string>())

// Whole sentences built here: Prettier puts text that follows an element on a line of its own.
const summary = computed(() => {
	const p = props.preview
	const packs = plural(p.selection.packs.length, "pack", "packs")
	return `${packs} from release ${p.release_sequence}: ${changesText(p.writes, p.deletes)}.`
})
const readText = computed(() => {
	const version = props.preview.compatibility.version?.replace(/^v/, "")
	const read = `The manager was read ${formatDate(props.preview.read_at, dFormats.datetime)}`
	return version ? `${read}; it runs Wazuh ${version}.` : `${read}.`
})
const compatibilityClass = computed(() => {
	const c = props.preview.compatibility
	return !c.supported
		? "text-error text-xs"
		: c.tested_here === false || c.version === null
			? "text-warning text-xs"
			: "text-secondary text-xs"
})
const prerequisites = computed(() =>
	props.preview.packs.flatMap(pack => pack.prerequisites.map(item => ({ pack: pack.title, ...item })))
)
const levelsText = computed(() => {
	const entries = Object.entries(props.preview.level_counts)
	if (!entries.length) return ""
	return `Levels of the deployed rules: ${entries.map(([level, count]) => `level ${level} × ${count}`).join(", ")}.`
})

function toggleDiff(name: string) {
	const next = new Set(openDiffs.value)
	if (next.has(name)) next.delete(name)
	else next.add(name)
	openDiffs.value = next
}

function fileLine(file: FilePlan): string {
	return [file.pack, fileContents(file), fileActionNote(file)].filter(Boolean).join(" · ")
}

function conflictText(c: RuleConflict): string {
	const other = c.other_is_stock ? `${c.other_file} (Wazuh's own)` : c.other_file
	return `Rule ${c.rule_id} is in ${c.file} and ${other}: Wazuh keeps ${c.kept} and drops ${c.dropped} (7612).`
}

function highLevelText(r: HighLevelRule): string {
	return `Rule ${r.rule_id}, level ${r.level}, in ${r.file}.`
}

function listText(list: ListCheck): string {
	const rules = `rules ${list.rules.join(", ")}`
	if (list.declared === false) return `${list.path} (${rules}) isn't declared in ossec.conf's <ruleset>.`
	if (list.present === false) return `${list.path} (${rules}) isn't on the manager.`
	if (list.declared === null || list.present === null) return `${list.path} (${rules}) couldn't be checked.`
	return `${list.path} (${rules}) is loaded.`
}

function addPacksText(packs: string[]): string {
	return `Add ${packs.join(", ")} to this deploy`
}
</script>
