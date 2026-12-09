<template>
	<div class="flex flex-col gap-4" data-testid="customer-talon-automation">
		<div class="flex flex-col gap-1">
			<h3 class="text-lg font-bold">AI Analyst automation</h3>
			<p class="text-secondary text-sm">
				What the AI Analyst's automatic investigations may run on an alert's own host for this customer. Chat
				never runs anything automatically.
			</p>
		</div>

		<n-alert type="info" :bordered="false" size="small" data-testid="automation-help">
			Every level starts off, and you can pick any mode directly. We suggest
			<b>shadow</b>
			first: it runs every check and records what would have run, without running anything, so you can review it
			before switching a level to auto. Shadow is optional. At levels 2–4, auto is earned: it runs as propose
			until people's decisions on the level's actions agree with Talon often enough, or an admin turns it on
			without evidence.
		</n-alert>

		<n-alert v-if="failure" type="error" :bordered="false" size="small" data-testid="automation-error">
			{{ failure.detail }}
		</n-alert>
		<n-alert v-if="rereadNote" type="info" :bordered="false" size="small" data-testid="automation-reread">
			{{ rereadNote }}
		</n-alert>

		<n-spin :show="loading">
			<div v-if="policy" class="flex flex-col gap-4">
				<n-alert
					v-if="!policy.automation_enabled"
					type="warning"
					:bordered="false"
					size="small"
					data-testid="automation-switch-off"
				>
					The global automation switch (AI Analyst, Settings) is off: nothing starts for any customer,
					whatever this policy says.
				</n-alert>
				<n-alert
					v-if="!policy.service_user_assigned"
					type="warning"
					:bordered="false"
					size="small"
					data-testid="automation-unassigned"
				>
					The Talon service user isn't assigned this customer, so CoPilot refuses to raise any level. Assign
					it first.
				</n-alert>

				<!-- What Talon's verdicts look like for this customer (D104 b): context beside the gates, never deciding. -->
				<TalonAutomationVerdicts :customer-code />

				<n-card
					v-for="level of AUTOMATION_LEVELS"
					:key="level"
					size="small"
					:data-testid="`automation-level-${level}`"
				>
					<div class="flex flex-col gap-3">
						<div class="flex flex-wrap items-center gap-2">
							<span class="font-semibold">Level {{ level }}: {{ LEVEL_TEXT[level].title }}</span>
							<n-tag
								v-if="!policy.startable_levels.includes(level)"
								size="small"
								:bordered="false"
								:data-testid="`automation-level-${level}-unavailable`"
							>
								Not available yet
							</n-tag>
							<n-tag v-if="RISK_LEVELS.includes(level)" size="small" type="warning" :bordered="false">
								Needs a risk acknowledgement
							</n-tag>
						</div>
						<p class="text-secondary text-sm">{{ LEVEL_TEXT[level].detail }}</p>
						<n-radio-group
							:value="modes[modeKey(level)]"
							size="small"
							:name="`automation-level-${level}-mode`"
							:disabled="saving"
							@update:value="(mode: TalonAutomationMode) => (modes[modeKey(level)] = mode)"
						>
							<n-radio-button
								v-for="mode of AUTOMATION_MODES"
								:key="mode"
								:value="mode"
								:data-testid="`automation-level-${level}-${mode}`"
							>
								{{ MODE_TEXT[mode].label }}
							</n-radio-button>
						</n-radio-group>
						<p class="text-secondary text-xs" :data-testid="`automation-level-${level}-mode-text`">
							{{ modeDetail(level, modes[modeKey(level)]) }}
						</p>
						<p v-if="!policy.startable_levels.includes(level)" class="text-secondary text-xs">
							CoPilot can't start this level's automated actions yet: its mode is saved, and an auto start
							is refused until a later release.
						</p>
						<TalonAutomationLevel2Artifacts
							v-if="level === 2"
							v-model="level2Artifacts"
							:approved="policy.level_2_approved_artifacts"
							:stored="policy.level_2_artifacts"
							:settings="collections.settings.value"
							:settings-failed="collections.failed.value"
							:disabled="saving"
						/>
						<TalonAutomationFiles
							v-if="level === 2 && files"
							v-model="files"
							:policy
							:level2-mode="modes.level_2_mode"
							:settings="collections.settings.value"
							:settings-failed="collections.failed.value"
							:disabled="saving"
						/>
						<TalonAutomationGate
							v-if="gateFor(level)"
							:gate="gateFor(level)!"
							:model="policy.automation_model ?? null"
							:blocked-reason="promoteBlocked"
							:busy="promoting || saving"
							@promote="kind => requestPromote(level, kind)"
						/>
					</div>
				</n-card>

				<n-card size="small" title="Caps" data-testid="automation-caps">
					<p class="text-secondary mb-3 text-sm">
						You can only lower a cap below its default; leave the field empty to keep the default. CoPilot
						enforces the caps marked "Enforced" today; the others are stored for the levels that use them.
					</p>
					<n-table size="small" :bordered="false">
						<thead>
							<tr>
								<th>Cap</th>
								<th class="text-right">Default</th>
								<th>Override</th>
								<th class="text-right">In force</th>
								<th />
							</tr>
						</thead>
						<tbody>
							<tr v-for="name of capNames" :key="name" :data-testid="`automation-cap-${name}`">
								<td>
									<div>{{ capLabel(name) }}</div>
									<div class="text-secondary font-mono text-xs">{{ name }}</div>
								</td>
								<td class="text-right font-mono">
									{{ policy.cap_defaults[name] }}
									<div v-if="capSize(name, policy.cap_defaults[name])" class="text-secondary text-xs">
										{{ capSize(name, policy.cap_defaults[name]) }}
									</div>
								</td>
								<td>
									<n-input-number
										v-model:value="capOverrides[name]"
										size="small"
										clearable
										:min="0"
										:max="policy.cap_defaults[name]"
										:precision="0"
										:placeholder="String(policy.cap_defaults[name])"
										:disabled="saving"
										class="w-44"
										:data-testid="`automation-cap-${name}-override`"
									/>
								</td>
								<td class="text-right font-mono">
									{{ policy.effective_caps[name] }}
									<div
										v-if="capSize(name, policy.effective_caps[name])"
										class="text-secondary text-xs"
									>
										{{ capSize(name, policy.effective_caps[name]) }}
									</div>
								</td>
								<td>
									<n-tag
										v-if="policy.enforced_caps.includes(name)"
										size="small"
										type="info"
										:bordered="false"
									>
										Enforced
									</n-tag>
								</td>
							</tr>
						</tbody>
					</n-table>
				</n-card>

				<n-card size="small" title="Decisions" data-testid="automation-decisions">
					<p class="text-secondary mb-3 text-sm">
						What automation started, or would have started in a dry run, for this customer, and people's
						decisions on it: “Appropriate” or “Should not have run” on an automated start, “Would run” or
						“Would not run” on a dry run. At levels 2–4 these decisions earn auto, or take it away. An
						admin, or a responder assigned to the customer, decides here or on the alert's AI Analyst tab.
					</p>
					<TalonAutomationStarts :customer-code @gate="onGate" />
				</n-card>

				<div class="flex flex-wrap items-center justify-between gap-3">
					<div class="text-secondary flex flex-col gap-1 text-xs">
						<span v-if="!policy.exists" data-testid="automation-no-row">
							No policy saved for this customer yet: every level is off.
						</span>
						<span v-if="policy.updated_at">
							Version {{ policy.version }}, last changed
							{{ formatUtc(policy.updated_at) }}
							<template v-if="policy.updated_by_username">by {{ policy.updated_by_username }}</template>
						</span>
						<span v-if="policy.risk_acknowledged_at" data-testid="automation-risk-recorded">
							Risk of levels 3–4 acknowledged
							{{ formatUtc(policy.risk_acknowledged_at) }}
							<template v-if="policy.risk_acknowledged_by_username">
								by {{ policy.risk_acknowledged_by_username }}
							</template>
						</span>
					</div>
					<div class="flex flex-wrap items-center gap-2">
						<span v-if="!globsValid" class="text-error text-xs" data-testid="automation-globs-invalid">
							Fix level 2's file globs to save.
						</span>
						<n-button
							size="small"
							:disabled="saving || loading"
							data-testid="automation-reload"
							@click="reload()"
						>
							Reload
						</n-button>
						<n-button
							size="small"
							:disabled="!dirty || saving"
							data-testid="automation-reset"
							@click="reset()"
						>
							Reset
						</n-button>
						<n-button
							size="small"
							type="primary"
							:disabled="!dirty || !capsValid || !globsValid"
							:loading="saving && !riskLevels.length"
							data-testid="automation-save"
							@click="requestSave()"
						>
							Save
						</n-button>
					</div>
				</div>
			</div>
		</n-spin>

		<TalonAutomationRiskDialog
			:show="riskLevels.length > 0"
			:customer-code
			:levels="riskLevels"
			:risk-text="policy?.risk_acknowledgement_text ?? ''"
			:saving
			@cancel="riskLevels = []"
			@confirm="save(true)"
		/>
		<TalonAutomationPromoteDialog
			:show="promoteTarget !== null"
			:customer-code
			:gate="promoteTarget ? gateFor(promoteTarget.level) : null"
			:kind="promoteTarget?.kind ?? null"
			:acknowledgement-text="policy?.no_evidence_acknowledgement_text ?? ''"
			:saving="promoting"
			@cancel="promoteTarget = null"
			@confirm="promote()"
		/>
	</div>
</template>

<script setup lang="ts">
// The customer's "AI Automation" tab (talon-analyst D85, plan AP-2 frontend; CoPilot's
// `GET`/`PUT /api/talon/v2/automation/{customer_code}`): each level's mode, any mode selectable
// directly (Q2), with shadow suggested; the caps CoPilot reports. Raising level 3 or 4 asks for
// CoPilot's honest-risk acknowledgement first (Q7). Admins only: the tab is hidden for anyone else,
// and CoPilot refuses anyone else by the database role.
//
// The agreement gate (plan AP-2b, SPEC D104): at levels 2–4 the mode chosen here is the target, and
// each level's gate shows what CoPilot enforces, the evidence and the last demotion, with "Turn on
// auto" (`POST …/promote`) when earned and "Turn on auto without evidence…" when not. The Decisions
// card lists the customer's automated starts and dry runs to decide on (`TalonAutomationStarts`).
// Above the levels, the verdict context (D104 b, `TalonAutomationVerdicts`): Talon's severity against
// people's verdicts, counted by talon-analyst; context only. Level 2's card edits the customer's
// level-2 artifacts (plan AP-6a, SPEC D105; `TalonAutomationLevel2Artifacts`) and its single files
// (plan AP-6f, SPEC D107; `TalonAutomationFiles`: their mode and globs), saved with the rest.
import type { FilesForm } from "./files"
import type {
	TalonAutomationGatedLevel,
	TalonAutomationLevel,
	TalonAutomationLevelGate,
	TalonAutomationMode,
	TalonAutomationModes,
	TalonAutomationPolicy
} from "@/api/endpoints/talonAutomation"
import type { TalonFailure } from "@/api/endpoints/talonUsage"
import {
	NAlert,
	NButton,
	NCard,
	NInputNumber,
	NRadioButton,
	NRadioGroup,
	NSpin,
	NTable,
	NTag,
	useMessage
} from "naive-ui"
import { computed, onBeforeUnmount, reactive, ref, watch } from "vue"
import Api from "@/api"
import {
	AUTOMATION_LEVELS,
	AUTOMATION_MODES,
	buildPolicyUpdate,
	isGatedLevel,
	isVersionConflict,
	modeKey,
	modesOf,
	RISK_LEVELS,
	riskRaises,
	sameValues,
	uniqueSorted
} from "@/api/endpoints/talonAutomation"
import { talonFailure } from "@/api/endpoints/talonUsage"
import { parseUtc } from "@/components/talonChat/v2/approvals"
import { useSettingsStore } from "@/stores/settings"
import { formatDate } from "@/utils/format"
import { capLabel, capSize, LEVEL_TEXT, MODE_TEXT, modeDetail } from "./automation"
import { filesChanged, filesForm, filesValid, formGlobs, rebaseFiles } from "./files"
import TalonAutomationFiles from "./TalonAutomationFiles.vue"
import TalonAutomationGate from "./TalonAutomationGate.vue"
import TalonAutomationLevel2Artifacts from "./TalonAutomationLevel2Artifacts.vue"
import TalonAutomationPromoteDialog from "./TalonAutomationPromoteDialog.vue"
import TalonAutomationRiskDialog from "./TalonAutomationRiskDialog.vue"
import TalonAutomationStarts from "./TalonAutomationStarts.vue"
import TalonAutomationVerdicts from "./TalonAutomationVerdicts.vue"
import { useCollectionSettings } from "./useCollectionSettings"

const { customerCode } = defineProps<{ customerCode: string }>()

const message = useMessage()
const dFormats = useSettingsStore().dateFormat

/** CoPilot's naive UTC datetimes, in the reader's time zone (as the gate's times are). */
function formatUtc(value: string | null): string {
	const date = parseUtc(value)
	return date ? String(formatDate(date, dFormats.datetime)) : ""
}

const loading = ref(false)
const saving = ref(false)
const failure = ref<TalonFailure | null>(null)
/** Set after a stale-version 409: the policy was read again and the admin's edit kept. */
const rereadNote = ref<string | null>(null)
const policy = ref<TalonAutomationPolicy | null>(null)

const modes = reactive<TalonAutomationModes>({
	level_1_mode: "off",
	level_2_mode: "off",
	level_3_mode: "off",
	level_4_mode: "off"
})
const capOverrides = reactive<Record<string, number | null>>({})
/** The customer's level-2 artifacts as edited (each once, sorted). */
const level2Artifacts = ref<string[]>([])
/** Level 2's single files as edited; null from a CoPilot before AP-6f. */
const files = ref<FilesForm | null>(null)
/** The deployment's level-2 approvals and their pin state. */
const collections = useCollectionSettings()
/** The levels 3–4 a pending save raises: non-empty while the risk dialog is open. */
const riskLevels = ref<TalonAutomationLevel[]>([])

/** The caps as CoPilot names them, in its order. */
const capNames = computed(() => Object.keys(policy.value?.cap_defaults ?? {}))

function storedOverride(name: string): number | null {
	return policy.value?.caps?.[name] ?? null
}

function reset() {
	const current = policy.value
	if (!current) return
	Object.assign(modes, modesOf(current))
	level2Artifacts.value = uniqueSorted(current.level_2_artifacts ?? [])
	files.value = filesForm(current)
	for (const name of Object.keys(capOverrides)) delete capOverrides[name]
	for (const name of capNames.value) capOverrides[name] = storedOverride(name)
}

const dirty = computed(() => {
	const current = policy.value
	if (!current) return false
	if (AUTOMATION_LEVELS.some(level => modes[modeKey(level)] !== current[modeKey(level)])) return true
	if (!sameValues(level2Artifacts.value, current.level_2_artifacts)) return true
	if (files.value && filesChanged(current, files.value)) return true
	return capNames.value.some(name => (capOverrides[name] ?? null) !== storedOverride(name))
})

/** A level 2–4's gate as CoPilot answered it (none from a CoPilot before AP-2b). */
function gateFor(level: number): TalonAutomationLevelGate | null {
	if (!isGatedLevel(level)) return null
	return policy.value?.level_gates?.find(gate => gate.level === level) ?? null
}

const promoting = ref(false)
/** The level an admin is turning auto on for, and how: open while the confirm shows. */
const promoteTarget = ref<{ level: TalonAutomationGatedLevel; kind: "earned" | "override" } | null>(null)

/** Why "Turn on auto" isn't offered now. A promotion reads the saved policy, so unsaved edits come first. */
const promoteBlocked = computed(() => {
	if (dirty.value) return "Save or reset your changes first."
	if (policy.value && !policy.value.service_user_assigned)
		return "Assign the Talon service user to this customer first."
	return null
})

function requestPromote(level: TalonAutomationLevel, kind: "earned" | "override") {
	if (!isGatedLevel(level) || promoteBlocked.value || promoting.value) return
	promoteTarget.value = { level, kind }
}

async function promote() {
	const current = policy.value
	const target = promoteTarget.value
	if (!current || !target || promoting.value) return
	promoting.value = true
	failure.value = null
	rereadNote.value = null
	let conflict = false
	try {
		const res = await Api.talonAutomation.promote(customerCode, {
			level: target.level,
			acknowledge_no_evidence: target.kind === "override",
			expected_version: current.version
		})
		policy.value = res.data
		reset()
		message.success(`Level ${target.level} is on auto`)
	} catch (err) {
		failure.value = talonFailure(err)
		conflict = isVersionConflict(failure.value)
	} finally {
		promoteTarget.value = null
		promoting.value = false
	}
	if (conflict) await load({ keepError: true })
}

/**
 * A decision changed a level's gate. CoPilot may have demoted it (a new policy version), so read the
 * policy again; an unsaved edit is kept.
 */
function onGate(gate: TalonAutomationLevelGate) {
	const current = policy.value
	if (!current?.level_gates) return
	const before = current.level_gates.find(entry => entry.level === gate.level)
	current.level_gates = current.level_gates.map(entry => (entry.level === gate.level ? gate : entry))
	if (before && (before.effective_mode !== gate.effective_mode || before.state !== gate.state)) {
		load(dirty.value ? { keepEdit: true } : {})
	}
}

const capsValid = computed(() =>
	capNames.value.every(name => {
		const value = capOverrides[name]
		const max = policy.value?.cap_defaults[name]
		return value === null || value === undefined || (max !== undefined && value >= 0 && value <= max)
	})
)
const globsValid = computed(() => !policy.value || !files.value || filesValid(policy.value, files.value))

let controller: AbortController | null = null

/**
 * Read the policy. `keepEdit`: after a stale-version 409, take the current row (and its version)
 * but keep the admin's modes and overrides, so they review them against it and save again. Their
 * files edits are applied to the files as stored now (`rebaseFiles`).
 * `keepError`: keep the refusal shown (a promotion refused for a stale version).
 */
async function load(options: { keepEdit?: boolean; keepError?: boolean } = {}) {
	controller?.abort()
	controller = new AbortController()
	const signal = controller.signal
	loading.value = true
	if (!options.keepEdit && !options.keepError) {
		failure.value = null
		rereadNote.value = null
	}
	try {
		const res = await Api.talonAutomation.getPolicy(customerCode, signal)
		const before = policy.value
		policy.value = res.data
		if (options.keepEdit) {
			for (const name of capNames.value) {
				if (!(name in capOverrides)) capOverrides[name] = storedOverride(name)
			}
			files.value = rebaseFiles(before, files.value, res.data)
			rereadNote.value = `The policy was read again (version ${res.data.version}). Your edit is kept: review it against the current values, then save again.`
		} else {
			reset()
		}
	} catch (err) {
		if (signal.aborted) return
		failure.value = talonFailure(err)
	} finally {
		if (!signal.aborted) loading.value = false
	}
}

/** Both reads: an approval made through the API since shows with its pin state. */
function reload() {
	load()
	collections.load()
}

function requestSave() {
	const current = policy.value
	if (!current || !dirty.value || !capsValid.value || !globsValid.value) return
	const raised = riskRaises(modesOf(current), modesOf(modes))
	if (raised.length) {
		riskLevels.value = raised
		return
	}
	save(false)
}

async function save(acknowledgeRisk: boolean) {
	const current = policy.value
	if (!current || saving.value) return
	saving.value = true
	failure.value = null
	rereadNote.value = null
	let conflict = false
	try {
		const filesEdit = files.value && { mode: files.value.mode, globs: formGlobs(current, files.value) }
		const body = buildPolicyUpdate(current, modes, capOverrides, acknowledgeRisk, level2Artifacts.value, filesEdit)
		const res = await Api.talonAutomation.putPolicy(customerCode, body)
		policy.value = res.data
		reset()
		message.success("Automation policy saved")
	} catch (err) {
		// The edit stays. Another admin's change (a stale-version 409): read the policy again.
		failure.value = talonFailure(err)
		conflict = isVersionConflict(failure.value)
	} finally {
		riskLevels.value = []
		saving.value = false
	}
	if (conflict) await load({ keepEdit: true })
}

watch(
	() => customerCode,
	() => load(),
	{ immediate: true }
)
collections.load()
onBeforeUnmount(() => controller?.abort())
</script>
