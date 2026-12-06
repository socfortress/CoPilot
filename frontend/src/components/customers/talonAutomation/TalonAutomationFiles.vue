<template>
	<div class="border-default flex flex-col gap-3 rounded-md border px-3 py-2" data-testid="automation-files">
		<div class="flex flex-col gap-1">
			<div class="flex flex-wrap items-center gap-2">
				<span class="text-sm font-semibold">Single files</span>
				<n-tag
					v-if="approval"
					size="tiny"
					:type="approval.type"
					:bordered="false"
					data-testid="automation-files-approval"
				>
					{{ approval.text }}
				</n-tag>
			</div>
			<p class="text-secondary text-xs">{{ FILES_TEXT }}</p>
		</div>
		<n-alert
			v-if="!policy.file_collection_approved"
			type="info"
			:bordered="false"
			size="small"
			data-testid="automation-files-not-approved"
		>
			{{ FILES_NOT_APPROVED_TEXT }}
		</n-alert>

		<div class="flex flex-col gap-2">
			<n-radio-group
				:value="form.mode"
				size="small"
				name="automation-files-mode"
				:disabled
				@update:value="(mode: TalonAutomationMode) => (form = { ...form, mode })"
			>
				<n-radio-button
					v-for="mode of AUTOMATION_MODES"
					:key="mode"
					:value="mode"
					:data-testid="`automation-files-${mode}`"
				>
					{{ MODE_TEXT[mode].label }}
				</n-radio-button>
			</n-radio-group>
			<p class="text-secondary text-xs" data-testid="automation-files-mode-text">
				{{ FILE_MODE_TEXT[form.mode] }}
			</p>
			<!-- Beside a choice not saved yet: after a conflict, the mode another admin saved meanwhile. -->
			<p
				v-if="policy.file_mode && form.mode !== policy.file_mode"
				class="text-sm"
				data-testid="automation-files-saved-mode"
			>
				Saved mode: {{ MODE_TEXT[policy.file_mode].label }}
			</p>
			<p v-if="runsAs" class="text-sm" data-testid="automation-files-runs-as">{{ runsAs }}</p>
		</div>

		<div class="flex flex-col gap-1">
			<span class="text-sm font-semibold">Where files may be collected from</span>
			<p class="text-secondary text-xs">{{ GLOBS_TEXT }}</p>
		</div>
		<div v-for="box of boxes" :key="box.os" class="flex flex-col gap-1" :data-testid="`automation-files-${box.os}`">
			<div class="flex items-center justify-between gap-2 text-xs">
				<span class="font-semibold">{{ OS_LABEL[box.os] }}</span>
				<span
					:class="box.count > MAX_GLOBS ? 'text-error' : 'text-secondary'"
					:data-testid="`automation-files-${box.os}-count`"
				>
					{{ box.count ? `${box.count} of at most ${MAX_GLOBS}` : "None: no file is collected" }}
				</span>
			</div>
			<n-alert
				v-if="box.os === 'linux'"
				type="warning"
				:bordered="false"
				size="small"
				data-testid="automation-files-linux-caution"
			>
				{{ LINUX_GLOBS_CAUTION }}
			</n-alert>
			<n-input
				:value="form.text[box.os]"
				type="textarea"
				size="small"
				class="font-mono"
				:autosize="{ minRows: 2, maxRows: 12 }"
				:placeholder="GLOB_EXAMPLE[box.os]"
				:disabled
				:status="box.errors.length || box.count > MAX_GLOBS ? 'error' : undefined"
				:input-props="{ 'aria-label': `${OS_LABEL[box.os]} file globs, one per line`, spellcheck: false }"
				:data-testid="`automation-files-${box.os}-globs`"
				@update:value="(text: string) => (form = { ...form, text: { ...form.text, [box.os]: text } })"
			/>
			<p
				v-for="error of box.errors"
				:key="error.line"
				class="text-error text-xs"
				:data-testid="`automation-files-${box.os}-error`"
			>
				Line {{ error.line }}
				<span class="font-mono break-all"><TalonUntrusted :text="error.glob" /></span>
				{{ error.problem }}
			</p>
			<div
				v-for="(glob, index) of box.invalid"
				:key="index"
				class="flex flex-wrap items-center gap-2 text-xs"
				:data-testid="`automation-files-${box.os}-invalid`"
			>
				<n-tag size="tiny" type="warning" :bordered="false">Not a valid glob: never matches</n-tag>
				<TalonCommandText :text="glob" inline />
				<n-button size="tiny" :disabled @click="remove(box.os, glob)">Remove</n-button>
			</div>
		</div>

		<n-collapse arrow-placement="right">
			<n-collapse-item name="never">
				<template #header>
					<span class="text-secondary text-xs" data-testid="automation-files-never">
						{{ NEVER_COLLECTED_TEXT }}
					</span>
				</template>
				<div class="flex flex-col gap-3 text-xs" data-testid="automation-files-never-list">
					<p class="text-secondary">{{ NEVER_COLLECTED_HELP }}</p>
					<div v-for="[label, groups] of neverCollected" :key="label" class="flex flex-col gap-1">
						<span class="font-semibold">{{ label }}</span>
						<p v-for="group of groups" :key="group.what">
							{{ group.what }}:
							<span class="text-secondary font-mono">{{ group.patterns.join(", ") }}</span>
						</p>
					</div>
				</div>
			</n-collapse-item>
		</n-collapse>
	</div>
</template>

<script setup lang="ts">
// Level 2's single files (talon-analyst plan AP-6f, SPEC D107), on the level-2 card of the AI Automation
// section and saved with the rest of the policy: their own mode (a file runs in the stricter of it and
// level 2's), the globs a path must match per OS, and what is never collected. The deployment's approval
// is set through the API only, as level 2's artifacts' is; its pin state comes from the collection
// setting. The words and the globs' check are `files.ts`'s; CoPilot checks every glob again.
import type { FilesForm } from "./files"
import type {
	TalonAutomationFileOs,
	TalonAutomationMode,
	TalonAutomationPolicy,
	TalonCollectionSettings
} from "@/api/endpoints/talonAutomation"
import { NAlert, NButton, NCollapse, NCollapseItem, NInput, NRadioButton, NRadioGroup, NTag } from "naive-ui"
import { computed } from "vue"
import { AUTOMATION_MODES, FILE_OSES } from "@/api/endpoints/talonAutomation"
import TalonCommandText from "@/components/talonChat/v2/TalonCommandText"
import TalonUntrusted from "@/components/talonChat/v2/TalonUntrusted"
import { MODE_TEXT } from "./automation"
import {
	FILE_MODE_TEXT,
	fileRunsAs,
	FILES_NOT_APPROVED_TEXT,
	FILES_TEXT,
	formGlobs,
	GLOB_EXAMPLE,
	globErrors,
	GLOBS_TEXT,
	keptInvalid,
	LINUX_GLOBS_CAUTION,
	MAX_GLOBS,
	NEVER_COLLECTED,
	NEVER_COLLECTED_HELP,
	NEVER_COLLECTED_TEXT,
	OS_LABEL,
	runsAsText
} from "./files"

const props = defineProps<{
	/** The policy as read. */
	policy: TalonAutomationPolicy
	/** Level 2's mode as chosen on the card, saved or not. */
	level2Mode: TalonAutomationMode
	/** The Talon collection setting; null until read, or after a failed read. */
	settings: TalonCollectionSettings | null
	settingsFailed: boolean
	disabled?: boolean
}>()

const form = defineModel<FilesForm>({ required: true })

const runsAs = computed(() => runsAsText(form.value.mode, fileRunsAs(props.policy, props.level2Mode, form.value.mode)))

/** The approval's state. A setting read before the approval says nothing about its definition. */
const approval = computed((): { type: "default" | "success" | "error"; text: string } | null => {
	if (!props.policy.file_collection_approved) return null
	const matches = props.settings?.file_collection_approved ? props.settings.file_definition_matches : undefined
	if (matches === false) return { type: "error", text: "Definition changed: won't run until approved again" }
	if (matches === null || props.settingsFailed) return { type: "default", text: "Approved; definition not checked" }
	return { type: "success", text: "Approved for this CoPilot" }
})

const boxes = computed(() => {
	const globs = formGlobs(props.policy, form.value)
	return FILE_OSES.map(os => ({
		os,
		count: globs[os].length,
		errors: globErrors(props.policy, form.value, os),
		invalid: keptInvalid(props.policy, form.value, os)
	}))
})

function remove(os: TalonAutomationFileOs, glob: string) {
	const removed = { ...form.value.removed, [os]: [...form.value.removed[os], glob] }
	form.value = { ...form.value, removed }
}

const neverCollected = [
	["Windows and Linux", NEVER_COLLECTED.both],
	["Windows", NEVER_COLLECTED.windows],
	["Linux", NEVER_COLLECTED.linux]
] as const
</script>
