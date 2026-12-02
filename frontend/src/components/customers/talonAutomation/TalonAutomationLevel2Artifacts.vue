<template>
	<div class="flex flex-col gap-2" data-testid="automation-level-2-artifacts">
		<div class="flex flex-col gap-1">
			<span class="text-sm font-semibold">Artifacts this customer allows at level 2</span>
			<p class="text-secondary text-xs">
				Talon names one of these, never a filter or any other value. An artifact can be added once it is
				approved for this CoPilot: the approval covers every customer and records the artifact's Velociraptor
				definition, so a changed definition stops it until it is approved again.
			</p>
		</div>
		<n-alert
			v-if="!approvedNames.length"
			type="info"
			:bordered="false"
			size="small"
			data-testid="automation-level-2-none-approved"
		>
			{{ NONE_APPROVED_TEXT }}
		</n-alert>
		<ul class="flex flex-col gap-2">
			<li
				v-for="row of rows"
				:key="row.name"
				class="flex flex-col gap-0.5"
				:data-testid="`automation-level-2-artifact-${row.name}`"
			>
				<div class="flex flex-wrap items-center gap-2">
					<n-checkbox
						:checked="row.checked"
						:disabled="disabled || !row.selectable"
						:data-testid="`automation-level-2-artifact-${row.name}-check`"
						@update:checked="(checked: boolean) => toggle(row.name, checked)"
					>
						{{ row.label }}
					</n-checkbox>
					<code class="text-secondary text-xs">{{ row.name }}</code>
					<n-tag
						v-if="row.tag"
						size="tiny"
						:type="row.tag.type"
						:bordered="false"
						:data-testid="`automation-level-2-artifact-${row.name}-tag`"
					>
						{{ row.tag.text }}
					</n-tag>
				</div>
				<p
					v-if="row.pins"
					class="text-secondary pl-6 text-xs"
					:data-testid="`automation-level-2-artifact-${row.name}-pins`"
				>
					Always sent with {{ row.pins }}.
				</p>
				<p v-if="row.note" class="text-secondary pl-6 text-xs">{{ row.note }}</p>
			</li>
		</ul>
		<p v-if="pinStateUnknown" class="text-secondary text-xs" data-testid="automation-level-2-pins-unknown">
			Whether each approved artifact's definition is still the approved one couldn't be read here.
		</p>
	</div>
</template>

<script setup lang="ts">
// The customer's level-2 artifacts (talon-analyst plan AP-6a, SPEC D105), on the level-2 card of the
// AI Automation section. Ticks edit the list the policy PUT sends (`v-model`); CoPilot adds a name
// only once it is approved for the deployment, so only approved artifacts can be ticked, and a name
// already on the list that isn't approved (any more) can only be unticked. The approval's pin state
// comes from `GET /talon/v2/settings/collections` (admin only, whatever "Talon v2" says): a failed read
// shows no state, never a wrong one. Names and values are CoPilot's catalogue's; the words are ours.
import type { TalonCollectionSettings } from "@/api/endpoints/talonAutomation"
import { NAlert, NCheckbox, NTag } from "naive-ui"
import { computed, onBeforeUnmount, onMounted, ref } from "vue"
import Api from "@/api"
import { artifactList } from "@/api/endpoints/talonAutomation"
import { level2Label, LEVEL_2_ARTIFACT_TEXT, NONE_APPROVED_TEXT } from "./automation"

type TagType = "default" | "warning" | "error"

const props = defineProps<{
	/** The policy's `level_2_approved_artifacts`: approved for this CoPilot (null or absent: none). */
	approved: string[] | null | undefined
	/** The list as saved (`level_2_artifacts`). */
	stored: string[] | null
	disabled?: boolean
}>()

const model = defineModel<string[]>({ required: true })

const settings = ref<TalonCollectionSettings | null>(null)
const settingsFailed = ref(false)
let controller: AbortController | null = null

async function load() {
	controller?.abort()
	controller = new AbortController()
	const signal = controller.signal
	try {
		settings.value = (await Api.talonAutomation.getCollectionSettings(signal)).data
		settingsFailed.value = false
	} catch {
		if (signal.aborted) return
		settings.value = null
		settingsFailed.value = true
	}
}

onMounted(load)
onBeforeUnmount(() => controller?.abort())

const approvedNames = computed(() => artifactList(props.approved ?? []))
const catalogue = computed(() => settings.value?.level_2_catalogue ?? {})
const matches = computed(() => settings.value?.level_2_definitions_match ?? {})
const pinStateUnknown = computed(() => settingsFailed.value && approvedNames.value.length > 0)

function tagFor(name: string, approved: boolean, listed: boolean): { type: TagType; text: string } | null {
	if (!approved) {
		if (listed) return { type: "warning", text: "Not approved: won't run" }
		// With nothing approved, the notice above says so once rather than on every row.
		return approvedNames.value.length ? { type: "default", text: "Not approved for this CoPilot" } : null
	}
	const match = matches.value[name]
	if (match === false) return { type: "error", text: "Definition changed: won't run until approved again" }
	if (match === null) return { type: "default", text: "Definition not checked" }
	return null
}

const rows = computed(() => {
	const stored = props.stored ?? []
	const names = artifactList([...Object.keys(catalogue.value), ...approvedNames.value, ...stored, ...model.value])
	return names.map(name => {
		const approved = approvedNames.value.includes(name)
		const checked = model.value.includes(name)
		const pins = Object.entries(catalogue.value[name] ?? {})
			.map(([key, value]) => `${key}=${value}`)
			.join(", ")
		return {
			name,
			label: level2Label(name),
			note: LEVEL_2_ARTIFACT_TEXT[name]?.note ?? null,
			checked,
			// Only an approved artifact can be added; one already ticked can always be taken off.
			selectable: approved || checked,
			tag: tagFor(name, approved, checked || stored.includes(name)),
			pins: pins || null
		}
	})
})

function toggle(name: string, checked: boolean) {
	model.value = checked ? artifactList([...model.value, name]) : model.value.filter(item => item !== name)
}
</script>
