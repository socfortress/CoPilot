/**
 * SH2: the Shuffle block types SH1 adds to /node-types and the answers of its three routes (status, catalogue,
 * workflows) for one customer, as the contract in SOAR_BUILDER_BACKLOG.md SH2 describes them and SH1's registry
 * (backend domain/nodes.py) declares them. Mocked data only:
 * TheHive 5 (credential required, one saved), Wazuh (no credential) and two workflows.
 */
import type { CatalogSources, ShuffleData, ShuffleSourceState } from "../../catalog"
import type {
	PlaybookNodeInputDef,
	PlaybookNodeType,
	PlaybookNodeTypesResponse,
	ShuffleApp,
	ShuffleCatalogueResponse,
	ShuffleCategory,
	ShuffleEnvironmentsResponse,
	ShuffleStatusResponse,
	ShuffleWorkflowsResponse
} from "@/types/playbooks.d"
import { fixtureSources, loaded, nodeTypesData } from "./catalogSources"

function inp(name: string, label: string, required: boolean, kind: PlaybookNodeInputDef["kind"] = "literal"): PlaybookNodeInputDef {
	return { name, label, kind, required }
}

/**
 * SH1's action inputs (domain/nodes.py): the app, action and credential are selects, the arguments a literal.
 * `environment`: SH3's optional runner input, added only when asked (an older registry has none).
 */
function ACTION_INPUTS(environment = false): PlaybookNodeInputDef[] {
	const out = [
		inp("app_id", "Shuffle app", true, "select"),
		inp("action", "Action", true, "select"),
		inp("credential_id", "Credential", false, "select"),
		inp("arguments", "Arguments (JSON)", false, "literal")
	]
	if (environment) out.push(inp("environment", "Runner", false, "select"))
	return out
}

/** SH1's workflow inputs: the workflow a select, the execution argument a literal. */
function WORKFLOW_INPUTS(): PlaybookNodeInputDef[] {
	return [inp("workflow_id", "Shuffle workflow", true, "select"), inp("execution_argument", "Execution argument (JSON)", false, "literal")]
}

function def(type: string, label: string, risk: "read" | "write" | "change", inputs: PlaybookNodeInputDef[]): PlaybookNodeType {
	return {
		type,
		label,
		category: risk === "read" ? "enrichment" : risk === "write" ? "action" : "response",
		description: `${label} through the customer's Shuffle`,
		icon: "carbon:flow-connection",
		inputs,
		required_scopes: ["analyst"],
		output_kind: "shuffle",
		risk,
		output_fields: ["status", "execution_id", "result", "steps"],
		app: "shuffle",
		taint: "untrusted",
		egress: "content",
		egress_to: ["Shuffle"],
		available: true
	}
}

/**
 * SH1's block types as its registry declares them: one action type and one workflow type per risk. `generic: true`
 * gives the one generic `shuffle_workflow` instead of the per-risk workflow types (a backend that doesn't split them).
 */
export function shuffleDefs(opts: { only?: string[]; generic?: boolean; environment?: boolean } = {}): PlaybookNodeType[] {
	const workflows = opts.generic
		? [def("shuffle_workflow", "Run a Shuffle workflow", "change", WORKFLOW_INPUTS())]
		: [
				def("shuffle_workflow_read", "Run a Shuffle workflow (read-only)", "read", WORKFLOW_INPUTS()),
				def("shuffle_workflow_write", "Run a Shuffle workflow (write)", "write", WORKFLOW_INPUTS()),
				def("shuffle_workflow_change", "Run a Shuffle workflow (destructive)", "change", WORKFLOW_INPUTS())
			]
	const all = [
		def("shuffle_action_read", "Shuffle action (read-only)", "read", ACTION_INPUTS(opts.environment)),
		def("shuffle_action_write", "Shuffle action (write)", "write", ACTION_INPUTS(opts.environment)),
		def("shuffle_action_change", "Shuffle action (destructive)", "change", ACTION_INPUTS(opts.environment)),
		...workflows
	]
	return opts.only ? all.filter(d => opts.only?.includes(d.type)) : all
}

/** The lab's node types plus Shuffle's (the apps[] row for Shuffle left out: the builder supplies its own). */
export function nodeTypesWithShuffle(opts: { only?: string[]; generic?: boolean; environment?: boolean } = {}): PlaybookNodeTypesResponse {
	const nt = nodeTypesData()
	nt.node_types = [...nt.node_types, ...shuffleDefs(opts)]
	return nt
}

export const CUSTOMER = "acme"

export function statusAnswer(
	available = true,
	reason: string | null = null,
	blocked?: { runs_blocked: boolean; runs_blocked_reason?: string | null }
): ShuffleStatusResponse {
	return { success: true, message: "ok", available, reason, apps_count: available ? 2 : 0, ...blocked }
}

/** SB-1: the server's fixed text for a customer whose Shuffle organization is shared (backend domain/shuffle.py SHARED_ORG). */
export const SHARED = "This customer's Shuffle organization is shared with other customers, so CoPilot won't use it for this customer"
/** SB-1: what CoPilot still does with a shared org under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG (a fixed text). */
export const SHARED_ALLOWED =
	"This customer's Shuffle organization is shared with other customers: CoPilot runs its apps on Shuffle Cloud, or on a runner a block names, and never its workflows"
/** SB-1: the workflows' message under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG. */
export const SHARED_WORKFLOWS =
	"This customer's Shuffle organization is shared with other customers, so CoPilot won't list or run its workflows for this customer"

/**
 * SB-1: the status of a shared org: refused (`usable` false: not available, reason and shared_reason the fixed text)
 * or used under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG (`usable` true: available, shared_reason says how).
 */
export function sharedStatus(usable = false, reason: string = usable ? SHARED_ALLOWED : SHARED): ShuffleStatusResponse {
	if (usable) return { ...statusAnswer(), shared: true, shared_reason: reason }
	return { success: true, message: "Shuffle is not available for this customer", available: false, reason, apps_count: null, shared: true, shared_reason: reason }
}

/** SB-1: the 409 the Shuffle routes answer for a shared org, as axios rejects with it. */
export function sharedRefusal(message: string = SHARED): Error {
	return Object.assign(new Error("Request failed with status code 409"), {
		response: { status: 409, data: { success: false, message, code: "shuffle_org_shared" } }
	})
}

/** SH3's runners: a default cloud runner online, an on-prem one offline, one whose state is unknown. */
export function environmentsAnswer(): ShuffleEnvironmentsResponse {
	return {
		success: true,
		message: "ok",
		environments: [
			{ name: "Cloud", type: "cloud", online: true, default: true },
			{ name: "onprem-1", type: "onprem", online: false, default: false },
			{ name: "edge", type: "onprem", online: null, default: false }
		]
	}
}

/** SH3's workflows with `steps_detail` (wf-1's last step carries a risk CoPilot doesn't know: read as change). */
export function workflowsWithSteps(): ShuffleWorkflowsResponse {
	const wf = workflowsAnswer()
	wf.workflows[0] = {
		...wf.workflows[0],
		steps: null,
		steps_detail: [
			{ label: "Look up IP", app: "OpenCTI", action: "search", risk: "read" },
			{ label: "Open case", app: "TheHive 5", action: "create_case", risk: "write" },
			{ label: "Tag it", app: "TheHive 5", action: "tag", risk: "bogus" }
		]
	}
	return wf
}

export function catalogueAnswer(): ShuffleCatalogueResponse {
	return {
		success: true,
		message: "ok",
		apps: [
			{
				app_id: "app-thehive",
				name: "TheHive 5",
				version: "1.2.0",
				categories: ["Cases"],
				credential_required: true,
				credentials: [{ id: "cred-1", label: "TheHive prod" }],
				actions: [
					{
						name: "get_case",
						title: "Get case",
						description: "Reads one case by its id, with its tasks and observables.",
						input_schema: { type: "object", properties: { case_id: { type: "string", description: "The case id" } }, required: ["case_id"] },
						risk: "read",
						hints: { read_only: true, destructive: false, idempotent: true, open_world: true }
					},
					{
						name: "create_case",
						title: "Create case",
						description: "Opens a case in TheHive.",
						input_schema: {
							type: "object",
							properties: {
								title: { type: "string", description: "The case title" },
								severity: { type: "integer", default: 2 },
								tlp: { type: "string", enum: ["WHITE", "GREEN", "AMBER"] },
								flag: { type: "boolean" },
								ratio: { type: "number" },
								tags: { type: "array" },
								custom: { type: ["object", "null"] }
							},
							required: ["title"]
						},
						risk: "write",
						hints: { read_only: false, destructive: false, idempotent: false, open_world: true }
					},
					{
						name: "delete_case",
						title: "Delete case",
						description: "Deletes a case and everything in it.",
						input_schema: { type: "object", properties: { case_id: { type: "string" } }, required: ["case_id"] },
						risk: "change",
						hints: { read_only: false, destructive: true, idempotent: true, open_world: true }
					}
				]
			},
			{
				app_id: "app-wazuh",
				name: "Wazuh",
				version: "4.9",
				categories: ["SIEM"],
				credential_required: false,
				credentials: [],
				actions: [
					{
						name: "list_agents",
						title: "List agents",
						description: "Lists the manager's agents.",
						input_schema: { type: "object", properties: {} },
						risk: "read",
						hints: { read_only: true }
					}
				]
			}
		]
	}
}

export function workflowsAnswer(): ShuffleWorkflowsResponse {
	return {
		success: true,
		message: "ok",
		workflows: [
			{ id: "wf-1", name: "Enrich IP", description: "Looks an IP up in OpenCTI.", steps: 3, apps: ["OpenCTI", "TheHive 5"], triggers: ["webhook"], risk: "read" },
			{ id: "wf-2", name: "Block on firewall", description: "Blocks an address.", steps: 2, apps: ["Fortinet"], triggers: [], risk: "change" }
		]
	}
}

export function shuffleData(customer = CUSTOMER, over: Partial<ShuffleData> = {}): ShuffleData {
	return {
		customer,
		status: statusAnswer(),
		catalogue: catalogueAnswer(),
		workflows: workflowsAnswer(),
		catalogueError: null,
		workflowsError: null,
		...over
	}
}

export function shuffleState(over: Partial<ShuffleSourceState> = {}): ShuffleSourceState {
	return { data: shuffleData(), loading: false, error: null, customer: CUSTOMER, requested: true, ...over }
}

/** Every source loaded, Shuffle's block types in the registry and the customer's Shuffle answered. */
export function shuffleSources(
	state: Partial<ShuffleSourceState> = {},
	registry: { only?: string[]; generic?: boolean; environment?: boolean } = {}
): CatalogSources {
	return fixtureSources({ nodeTypes: loaded(nodeTypesWithShuffle(registry)), shuffle: shuffleState(state) })
}

export const READ_KEY = `shuffle:${CUSTOMER}:app:app-thehive:get_case`
export const WRITE_KEY = `shuffle:${CUSTOMER}:app:app-thehive:create_case`
export const CHANGE_KEY = `shuffle:${CUSTOMER}:app:app-thehive:delete_case`
export const WF_READ_KEY = `shuffle:${CUSTOMER}:workflow:wf-1`
export const WF_CHANGE_KEY = `shuffle:${CUSTOMER}:workflow:wf-2`

// --- SH10: "any tool" categories (SH7b) -------------------------------------------------------------------

/** SH10: CrowdStrike, this customer's chosen EDR tool (one saved credential). */
export function crowdStrikeApp(): ShuffleApp {
	return {
		app_id: "app-cs",
		name: "CrowdStrike",
		version: "2.0",
		categories: ["EDR"],
		credential_required: true,
		credentials: [{ id: "cred-cs", label: "CS prod" }],
		actions: [
			{
				name: "contain_host",
				title: "Contain host",
				description: "Network-contains a host.",
				input_schema: { type: "object", properties: { hostname: { type: "string" } }, required: ["hostname"] },
				risk: "change",
				hints: { read_only: false, destructive: true }
			},
			{
				name: "search_hosts",
				title: "Search hosts",
				description: "Finds hosts by name.",
				input_schema: { type: "object", properties: { query: { type: "string" } } },
				risk: "read",
				hints: { read_only: true }
			}
		]
	}
}

/**
 * SH10: the catalogue's `categories` for one customer: EDR chosen (CrowdStrike: Isolate host → contain_host (change),
 * Search Hosts → search_hosts (read), List Alerts ambiguous, Unisolate host no action, and one label of its own),
 * Network with no tool chosen, IAM chosen but not activated, Intel whose actions couldn't be read, Email with no
 * labels at all. The other categories aren't listed.
 */
export function categoriesAnswer(): ShuffleCategory[] {
	const none = { action: null, risk: null, block_type: null, ambiguous: false, extra: false }
	return [
		{
			category: "EDR",
			key: "edr",
			app_id: "app-cs",
			app_name: "CrowdStrike",
			app_installed: true,
			actions_unavailable: false,
			labels: [
				{ label: "Isolate host", action: "contain_host", risk: "change", block_type: "shuffle_action_change", ambiguous: false, extra: false },
				{ label: "Search Hosts", action: "search_hosts", risk: "read", block_type: "shuffle_action_read", ambiguous: false, extra: false },
				{ label: "List Alerts", action: null, risk: null, block_type: null, ambiguous: true, extra: false },
				{ label: "Unisolate host", ...none },
				{ label: "Get process tree", action: "process_tree", risk: "read", block_type: "shuffle_action_read", ambiguous: false, extra: true }
			]
		},
		{ category: "Network", key: "network", app_id: null, app_name: null, app_installed: false, actions_unavailable: false, labels: [{ label: "Block IP", ...none }] },
		{ category: "IAM", key: "iam", app_id: "app-okta", app_name: "Okta", app_installed: false, actions_unavailable: false, labels: [{ label: "Disable user", ...none }] },
		{ category: "Intel", key: "intel", app_id: "app-misp", app_name: "MISP", app_installed: true, actions_unavailable: true, labels: [{ label: "Get IOC", ...none }] },
		{ category: "Email", key: "email", app_id: "app-mail", app_name: "Mailer", app_installed: true, actions_unavailable: false, labels: [] }
	]
}

/** SH10: the catalogue with CrowdStrike and the categories. */
export function catalogueWithCategories(over: Partial<ShuffleCatalogueResponse> = {}): ShuffleCatalogueResponse {
	const c = catalogueAnswer()
	return { ...c, apps: [...c.apps, crowdStrikeApp()], categories: categoriesAnswer(), categories_unavailable: false, ...over }
}

/** SH10: every source loaded and the customer's Shuffle answered with its categories. */
export function categorySources(over: Partial<ShuffleCatalogueResponse> = {}, state: Partial<ShuffleSourceState> = {}): CatalogSources {
	return shuffleSources({ data: shuffleData(CUSTOMER, { catalogue: catalogueWithCategories(over) }), ...state })
}

export const ISOLATE_KEY = `shuffle-any:${CUSTOMER}:edr:isolate host`
export const SEARCH_HOSTS_KEY = `shuffle-any:${CUSTOMER}:edr:search hosts`
