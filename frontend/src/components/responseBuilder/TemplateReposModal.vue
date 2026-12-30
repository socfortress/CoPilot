<template>
	<n-modal
		:show
		preset="card"
		title="Template repos"
		class="rb-scope rb-trepo"
		:style="{ width: 'min(760px, 94vw)' }"
		data-test="template-repos"
		@update:show="emit('update:show', $event)"
	>
		<p class="rb-trepo-intro">
			Templates are read from GitHub: SOCFortress's repo for every customer, and a customer's own repo for that customer only.
			Each file is checked as a save would check it; a file that fails is skipped and listed here, never offered.
		</p>

		<!-- the sources at their last read -->
		<section class="rb-trepo-sec">
			<header class="rb-trepo-head">
				<h3>Sources</h3>
				<n-button v-if="isAdmin" size="tiny" :loading="refreshing" data-test="trepo-refresh" @click="refresh">Read again</n-button>
			</header>
			<div class="rb-trepo-row" data-test="trepo-builtin">
				<span class="rb-trepo-name">Built-in</span>
				<span class="rb-trepo-meta">{{ builtinCount }} template(s), always available</span>
			</div>
			<div v-if="loading && !sources.length" class="rb-trepo-meta">Reading the repos</div>
			<div v-for="s in sources" :key="s.key" class="rb-trepo-row" data-test="trepo-source">
				<span class="rb-trepo-name">
					{{ s.kind === "socfortress" ? "SOCFortress repo" : `${visibleText(s.customer_code || "")} repo` }}
				</span>
				<span class="rb-trepo-meta">
					<code>{{ visibleText(s.repo) }}@{{ visibleText(s.branch) }}</code>
					·
					<span :class="s.ok ? 'rb-trepo-ok' : 'rb-trepo-bad'">
						{{ s.ok ? `${s.template_count} template(s)` : visibleText(s.error || "Not read") }}
					</span>
					<span v-if="!s.ok && s.template_count">(keeping the {{ s.template_count }} read before)</span>
					<span v-if="s.truncated">· only the first 500 files were read</span>
				</span>
				<details v-if="s.skipped.length" class="rb-trepo-skipped" data-test="trepo-skipped">
					<summary>{{ s.skipped.length }} file(s) skipped</summary>
					<ul>
						<li v-for="f in s.skipped" :key="f.path">
							<code>{{ visibleText(f.path) }}</code>
							: {{ visibleText(f.reason) }}
						</li>
					</ul>
				</details>
			</div>
			<p v-if="!loading && !sources.length && !socfortressRepo" class="rb-trepo-meta">
				Reading SOCFortress's repo is switched off on this deployment (PLAYBOOK_TEMPLATES_ENABLED).
			</p>
		</section>

		<!-- the customer repos (admin) -->
		<section v-if="isAdmin" class="rb-trepo-sec">
			<header class="rb-trepo-head">
				<h3>Customer repos</h3>
				<n-button size="tiny" data-test="trepo-add" @click="startEdit(null)">Add a repo</n-button>
			</header>
			<div v-if="!repos.length" class="rb-trepo-meta">No customer has a template repo yet.</div>
			<div v-for="r in repos" :key="r.customer_code" class="rb-trepo-row" data-test="trepo-repo">
				<span class="rb-trepo-name">{{ visibleText(r.customer_code) }}</span>
				<span class="rb-trepo-meta">
					<code>{{ visibleText(r.repo) }}@{{ visibleText(r.branch) }}</code>
					· {{ r.enabled ? "on" : "off" }} · {{ r.has_token ? "token set" : "no token (public repo)" }}
				</span>
				<span class="rb-trepo-actions">
					<n-button size="tiny" quaternary @click="startEdit(r)">Change</n-button>
					<n-button size="tiny" quaternary type="error" @click="remove(r)">Remove</n-button>
				</span>
			</div>

			<div v-if="editing" class="rb-trepo-form" data-test="trepo-form">
				<label>
					Customer
					<n-select
						v-model:value="form.customer_code"
						v-bind="WIDE_SELECT"
						size="small"
						filterable
						:options="customerOptions"
						:loading="customersLoading"
						:disabled="!!editingExisting"
						placeholder="Pick a customer"
					/>
				</label>
				<label>
					Repo (owner/name)
					<n-input v-model:value="form.repo" size="small" placeholder="acme-soc/playbook-templates" />
				</label>
				<label>
					Branch
					<n-input v-model:value="form.branch" size="small" placeholder="main" />
				</label>
				<label>
					Read token
					<n-input
						v-model:value="form.token"
						size="small"
						type="password"
						show-password-on="click"
						:placeholder="editingExisting?.has_token ? 'Leave empty to keep the stored token' : 'Only for a private repo'"
					/>
				</label>
				<label class="rb-trepo-switch">
					<n-switch v-model:value="form.enabled" size="small" />
					Read this repo
				</label>
				<div v-if="testResult" class="rb-trepo-test" :class="testResult.success ? 'rb-trepo-ok' : 'rb-trepo-bad'" data-test="trepo-test-result">
					{{ visibleText(testResult.message) }}
					<span v-if="testResult.skipped.length">· {{ testResult.skipped.length }} file(s) would be skipped</span>
				</div>
				<div class="rb-trepo-buttons">
					<n-button size="small" :loading="testing" :disabled="!formReady" data-test="trepo-test" @click="test">Test</n-button>
					<n-button size="small" type="primary" :loading="saving" :disabled="!formReady" data-test="trepo-save" @click="save">Save</n-button>
					<n-button size="small" quaternary @click="editing = false">Cancel</n-button>
				</div>
			</div>
		</section>
	</n-modal>
</template>

<script setup lang="ts">
// #1473: the template repos: SOCFortress's and the customers' own, with what each gave at its last read; an admin adds,
// tests, changes and removes a customer's repo. Every string from the API is a text node (visibleText), never markup;
// a token is write-only (never shown, an empty field keeps the stored one).
import type { TemplateRepoPointer, TemplateRepoTestResponse, TemplateSourceStatus } from "@/types/playbooks.d"
import { NButton, NInput, NModal, NSelect, NSwitch, useDialog, useMessage } from "naive-ui"
import { computed, reactive, ref, watch } from "vue"
import Api from "@/api"
import { useCustomerOptions } from "@/composables/useCustomerOptions"
import { WIDE_SELECT } from "./selectMenu"
import { visibleText } from "./untrustedText"

const props = defineProps<{ show: boolean; isAdmin: boolean }>()
const emit = defineEmits<{ (e: "update:show", v: boolean): void; (e: "changed"): void }>()

const message = useMessage()
const dialog = useDialog()
const { options: customerOptions, loading: customersLoading, load: loadCustomers } = useCustomerOptions()

const sources = ref<TemplateSourceStatus[]>([])
const repos = ref<TemplateRepoPointer[]>([])
const loading = ref(false)
const refreshing = ref(false)
const builtinCount = ref(0)
const socfortressRepo = ref<string | null>(null)

const editing = ref(false)
const editingExisting = ref<TemplateRepoPointer | null>(null)
const form = reactive({ customer_code: null as string | null, repo: "", branch: "main", token: "", enabled: true })
const testing = ref(false)
const saving = ref(false)
const testResult = ref<TemplateRepoTestResponse | null>(null)

const formReady = computed(() => !!form.customer_code && /^[\w.-]+\/[\w.-]+$/.test(form.repo.trim()) && !!form.branch.trim())

function errorText(err: unknown, fallback: string): string {
	const data = (err as { response?: { data?: { message?: string; detail?: string } } })?.response?.data
	return data?.message || data?.detail || fallback
}

async function load() {
	loading.value = true
	try {
		const res = await Api.playbooks.templateSources()
		sources.value = res.data.sources || []
		builtinCount.value = res.data.builtin_count ?? 0
		socfortressRepo.value = res.data.socfortress_repo ?? null
		if (props.isAdmin) repos.value = (await Api.playbooks.templateRepos()).data.repos || []
	} catch (err) {
		message.error(errorText(err, "Couldn't read the template repos"))
	} finally {
		loading.value = false
	}
}

async function refresh() {
	refreshing.value = true
	try {
		const res = await Api.playbooks.refreshTemplateSources()
		sources.value = res.data.sources || []
		message.success(res.data.message || "Template repos read")
		emit("changed")
	} catch (err) {
		message.error(errorText(err, "Couldn't read the template repos"))
	} finally {
		refreshing.value = false
	}
}

function startEdit(r: TemplateRepoPointer | null) {
	void loadCustomers()
	editingExisting.value = r
	form.customer_code = r?.customer_code ?? null
	form.repo = r?.repo ?? ""
	form.branch = r?.branch ?? "main"
	form.token = ""
	form.enabled = r?.enabled ?? true
	testResult.value = null
	editing.value = true
}

async function test() {
	testing.value = true
	try {
		const res = await Api.playbooks.testTemplateRepo({
			repo: form.repo.trim(),
			branch: form.branch.trim(),
			token: form.token.trim() || null,
			customer_code: form.customer_code
		})
		testResult.value = res.data
	} catch (err) {
		testResult.value = { success: false, message: errorText(err, "Couldn't test the repo"), template_count: 0, skipped: [] }
	} finally {
		testing.value = false
	}
}

async function save() {
	if (!form.customer_code) return
	saving.value = true
	try {
		await Api.playbooks.setTemplateRepo(form.customer_code, {
			repo: form.repo.trim(),
			branch: form.branch.trim(),
			token: form.token.trim() || null,
			enabled: form.enabled
		})
		message.success("Template repo saved: reading it now")
		editing.value = false
		await load()
		emit("changed")
	} catch (err) {
		message.error(errorText(err, "Couldn't save the template repo"))
	} finally {
		saving.value = false
	}
}

function remove(r: TemplateRepoPointer) {
	dialog.warning({
		title: "Remove template repo",
		content: `Remove ${r.customer_code}'s template repo? Its templates leave the Library; the GitHub repo is not touched.`,
		positiveText: "Remove",
		negativeText: "Cancel",
		onPositiveClick: async () => {
			try {
				await Api.playbooks.deleteTemplateRepo(r.customer_code)
				message.success("Template repo removed")
				await load()
				emit("changed")
			} catch (err) {
				message.error(errorText(err, "Couldn't remove the template repo"))
			}
		}
	})
}

watch(
	() => props.show,
	open => {
		if (open) void load()
	},
	{ immediate: true }
)
</script>

<style scoped lang="scss">
.rb-trepo-intro {
	margin: 0 0 12px;
	font-size: 12.5px;
	color: var(--rb-fg-2);
}
.rb-trepo-sec {
	margin-bottom: 16px;
}
.rb-trepo-head {
	display: flex;
	align-items: center;
	justify-content: space-between;
	margin-bottom: 6px;
	h3 {
		margin: 0;
		font-size: 13px;
		font-weight: 700;
	}
}
.rb-trepo-row {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 10px;
	padding: 6px 0;
	border-bottom: 1px solid var(--rb-line);
	font-size: 12.5px;
}
.rb-trepo-name {
	font-weight: 600;
	min-width: 9em;
}
.rb-trepo-meta {
	min-width: 0;
	overflow-wrap: anywhere;
	color: var(--rb-fg-2);
	code {
		font-family: var(--rb-mono);
	}
}
.rb-trepo-actions {
	margin-left: auto;
}
.rb-trepo-ok {
	color: var(--success-color);
}
.rb-trepo-bad {
	color: var(--error-color);
}
.rb-trepo-skipped {
	flex-basis: 100%;
	font-size: 12px;
	ul {
		margin: 4px 0 0 16px;
		padding: 0;
	}
}
.rb-trepo-form {
	display: grid;
	gap: 8px;
	margin-top: 10px;
	padding: 10px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	label {
		display: grid;
		gap: 3px;
		font-size: 12px;
	}
}
.rb-trepo-switch {
	display: flex !important;
	align-items: center;
	gap: 8px !important;
}
.rb-trepo-test {
	font-size: 12px;
}
.rb-trepo-buttons {
	display: flex;
	gap: 8px;
}
</style>
