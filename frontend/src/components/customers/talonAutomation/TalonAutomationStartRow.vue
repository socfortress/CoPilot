<template>
	<div
		class="border-default flex flex-col gap-2 rounded-md border px-3 py-2"
		:data-testid="`automation-start-${start.id}`"
	>
		<div class="flex flex-wrap items-center gap-2 text-sm">
			<n-tag size="small" :bordered="false" :data-testid="`automation-start-${start.id}-level`">
				{{ start.level === null ? "No level" : `Level ${start.level}` }}
			</n-tag>
			<n-tag
				size="small"
				:type="dryRun ? 'info' : 'warning'"
				:bordered="false"
				:data-testid="`automation-start-${start.id}-kind`"
			>
				{{ kindText(start) }}
			</n-tag>
			<span :data-testid="`automation-start-${start.id}-verdict`">{{ verdictText(start) }}</span>
			<span v-if="createdAt" class="text-secondary text-xs">{{ createdAt }}</span>
		</div>

		<div class="flex flex-wrap items-center gap-x-1 text-sm">
			<span class="font-mono" :data-testid="`automation-start-${start.id}-artifact`">
				<TalonUntrusted :text="start.artifact ?? 'No artifact'" />
			</span>
			<span class="text-secondary">on</span>
			<span class="font-mono" :data-testid="`automation-start-${start.id}-host`">
				<TalonUntrusted :text="start.hostname" />
			</span>
			<template v-if="showAlert">
				<span class="text-secondary">·</span>
				<RouterLink
					:to="{ name: 'IncidentManagement-Alert', params: { id: String(start.alert_id) } }"
					class="underline"
					:data-testid="`automation-start-${start.id}-alert`"
				>
					alert #{{ start.alert_id }}
				</RouterLink>
			</template>
		</div>

		<div v-if="start.file_path" class="flex flex-col gap-1" :data-testid="`automation-start-${start.id}-file`">
			<TalonCommandText :text="start.file_path" :test-id="`automation-start-${start.id}-file-path`" />
			<div
				v-if="fileState"
				class="text-secondary flex flex-wrap gap-x-3 text-xs"
				:data-testid="`automation-start-${start.id}-file-state`"
			>
				<span>{{ fileState }}</span>
				<span v-if="fileSize">{{ fileSize }}</span>
				<span v-if="start.file_sha256">
					SHA-256
					<span class="font-mono break-all">{{ start.file_sha256 }}</span>
				</span>
			</div>
		</div>
		<div
			v-if="start.parameters?.length"
			class="text-secondary flex flex-wrap gap-x-3 text-xs"
			:data-testid="`automation-start-${start.id}-parameters`"
		>
			<span v-for="([name, value], index) of start.parameters" :key="index" class="font-mono">
				<TalonUntrusted :text="name" />
				=
				<TalonUntrusted :text="value" />
			</span>
		</div>
		<div v-if="start.model || start.job_id" class="text-secondary flex flex-wrap gap-x-3 text-xs">
			<span v-if="start.model">
				Model
				<span class="font-mono"><TalonUntrusted :text="start.model" /></span>
			</span>
			<span v-if="start.job_id">
				Job
				<span class="font-mono"><TalonUntrusted :text="start.job_id" /></span>
			</span>
		</div>

		<div class="flex flex-wrap items-center gap-2" :data-testid="`automation-start-${start.id}-decision`">
			<template v-if="start.judgment && !editing">
				<n-tag
					size="small"
					:type="start.judgment === 'agree' ? 'success' : 'error'"
					:bordered="false"
					:data-testid="`automation-start-${start.id}-judgment`"
				>
					{{ judgmentLabel(start, start.judgment) }}
				</n-tag>
				<span v-if="start.judgment_reason" class="text-sm" :data-testid="`automation-start-${start.id}-reason`">
					{{ reasonText(start.judgment_reason) }}
					<span v-if="isNeutralReason(start.judgment_reason)" class="text-secondary text-xs">
						(counts neither way)
					</span>
				</span>
				<span v-if="judgedBy" class="text-secondary text-xs">{{ judgedBy }}</span>
				<template v-if="canDecide">
					<n-button
						text
						size="small"
						:disabled="saving"
						:data-testid="`automation-start-${start.id}-change`"
						@click="openEditor()"
					>
						Change
					</n-button>
					<n-button
						text
						size="small"
						:disabled="saving"
						:data-testid="`automation-start-${start.id}-clear`"
						@click="save(null)"
					>
						Clear
					</n-button>
				</template>
			</template>
			<template v-else-if="canDecide">
				<n-button
					size="small"
					:loading="saving && pending === 'agree'"
					:disabled="saving"
					:data-testid="`automation-start-${start.id}-agree`"
					@click="save('agree')"
				>
					{{ judgmentLabel(start, "agree") }}
				</n-button>
				<n-button
					size="small"
					:type="disagreeOpen ? 'error' : 'default'"
					:secondary="disagreeOpen"
					:disabled="saving"
					:data-testid="`automation-start-${start.id}-disagree`"
					@click="disagreeOpen = !disagreeOpen"
				>
					{{ judgmentLabel(start, "disagree") }}…
				</n-button>
				<template v-if="disagreeOpen">
					<n-select
						v-model:value="reason"
						:options="REASON_OPTIONS"
						size="small"
						placeholder="Why?"
						class="w-56!"
						:disabled="saving"
						:data-testid="`automation-start-${start.id}-reason-select`"
					/>
					<n-button
						size="small"
						type="error"
						:disabled="!reason || saving"
						:loading="saving && pending === 'disagree'"
						:data-testid="`automation-start-${start.id}-save`"
						@click="save('disagree')"
					>
						Save
					</n-button>
				</template>
				<n-button
					v-if="editing"
					text
					size="small"
					:disabled="saving"
					:data-testid="`automation-start-${start.id}-cancel`"
					@click="closeEditor()"
				>
					Cancel
				</n-button>
			</template>
			<span v-else class="text-secondary text-xs" :data-testid="`automation-start-${start.id}-undecided`">
				{{ notJudgeableText(start) ?? "Not decided" }}
			</span>
		</div>
	</div>
</template>

<script setup lang="ts">
// One automated start or dry run, and people's decision on it (talon-analyst plan AP-2b, SPEC D104):
// "Would run" / "Would not run" on a dry run, "Appropriate" / "Should not have run" on an automated
// start, a disagree with a reason from CoPilot's closed list. Everything talon-analyst's request
// named (host, artifact, parameters, model, job) is untrusted text (`TalonUntrusted`). A single file's
// path (plan AP-6f, SPEC D107) goes through the command renderer, since a valid path can also hold long
// runs of spaces, other space characters and letters of another script: every one of them shows, and
// the rows are cut to fit the box, so the end of a long path is never out of sight to the right.
import type {
	TalonAutomationJudgment,
	TalonAutomationJudgmentReason,
	TalonAutomationJudgmentResult,
	TalonAutomationStart
} from "@/api/endpoints/talonAutomation"
import { NButton, NSelect, NTag, useMessage } from "naive-ui"
import { computed, ref } from "vue"
import { RouterLink } from "vue-router"
import Api from "@/api"
import { talonFailure } from "@/api/endpoints/talonUsage"
import { parseUtc } from "@/components/talonChat/v2/approvals"
import TalonCommandText from "@/components/talonChat/v2/TalonCommandText"
import TalonUntrusted from "@/components/talonChat/v2/TalonUntrusted"
import { useSettingsStore } from "@/stores/settings"
import { formatBytes, formatDate } from "@/utils/format"
import { fileStateText } from "./files"
import {
	isDryRun,
	isNeutralReason,
	judgmentLabel,
	kindText,
	notJudgeableText,
	REASON_OPTIONS,
	reasonText,
	verdictText
} from "./gate"

const props = defineProps<{
	start: TalonAutomationStart
	/** The list's `can_judge`: an admin, or a responder assigned to the customer. */
	canJudge: boolean
	/** Link the row's alert (off on the alert's own page). */
	showAlert?: boolean
}>()

const emit = defineEmits<{
	(e: "judged", result: TalonAutomationJudgmentResult): void
}>()

const message = useMessage()
const dFormats = useSettingsStore().dateFormat

const saving = ref(false)
const pending = ref<TalonAutomationJudgment | null>(null)
const editing = ref(false)
const disagreeOpen = ref(false)
const reason = ref<TalonAutomationJudgmentReason | null>(null)

const dryRun = computed(() => isDryRun(props.start))
const canDecide = computed(() => props.canJudge && props.start.judgeable)
const fileState = computed(() => fileStateText(props.start))
const fileSize = computed(() => {
	const size = props.start.file_bytes
	return typeof size === "number" ? formatBytes(size) : null
})

function when(value: string | null): string | null {
	const date = parseUtc(value)
	return date ? formatDate(date, dFormats.datetime).toString() : null
}

const createdAt = computed(() => when(props.start.created_at))
const judgedBy = computed(() => {
	const at = when(props.start.judged_at)
	const by = props.start.judged_by_username
	if (!by && !at) return null
	return ["by", by, at ? `on ${at}` : null].filter(Boolean).join(" ")
})

function openEditor() {
	editing.value = true
	disagreeOpen.value = props.start.judgment === "disagree"
	reason.value = (props.start.judgment_reason as TalonAutomationJudgmentReason | null) ?? null
}

function closeEditor() {
	editing.value = false
	disagreeOpen.value = false
	reason.value = null
}

async function save(judgment: TalonAutomationJudgment | null) {
	if (saving.value || !canDecide.value) return
	if (judgment === "disagree" && !reason.value) return
	saving.value = true
	pending.value = judgment
	try {
		const res = await Api.talonAutomation.judgeStart(props.start.id, {
			judgment,
			reason: judgment === "disagree" ? reason.value : null
		})
		closeEditor()
		message.success(res.data.message || "Decision saved")
		emit("judged", res.data)
	} catch (err) {
		message.error(talonFailure(err).detail)
	} finally {
		saving.value = false
		pending.value = null
	}
}
</script>
