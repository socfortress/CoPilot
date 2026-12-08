import type {
	TalonAutomationFileGlobs,
	TalonAutomationFileOs,
	TalonAutomationMode,
	TalonAutomationPolicy,
	TalonAutomationStart
} from "@/api/endpoints/talonAutomation"
import { FILE_OSES, MODE_RANK, sameGlobs, sameValues, uniqueSorted } from "@/api/endpoints/talonAutomation"

/**
 * Level 2's single files (talon-analyst plan AP-6f, SPEC D107): their words, the form's state and its
 * check of the globs typed. Pure, so the views and their tests read the same text. CoPilot's backend
 * decides everything (`services/talon_file_paths.py`, `talon_automation.py`); nothing here allows a file.
 */

export const OS_LABEL: Record<TalonAutomationFileOs, string> = { windows: "Windows", linux: "Linux" }

export const GLOB_EXAMPLE: Record<TalonAutomationFileOs, string> = {
	windows: "C:\\Users\\*\\Downloads\\**",
	linux: "/home/*/Downloads/**"
}

/** What happens to a collected file (D107 c); a file's approval card says it too. */
export const FILE_KEPT_TEXT =
	"CoPilot keeps it in the host's data store as a zip with the password “infected” and deletes it after 30 days."

export const FILES_TEXT = `One file from the alert's own host, at a path the alert or its level-1 collections named: a program, a script, a download. ${FILE_KEPT_TEXT} Talon never gets its contents, only the size, times and SHA-256 of a file it collects itself. Files need a Talon release that asks for them: earlier ones never do. People's decisions on files count toward this level's agreement gate.`

/**
 * Each mode for files. On propose a file is an investigation's card (talon-analyst AP-6b), as a level's
 * action is: only while Talon's `TALON_AUTOMATION_PROPOSE` is on.
 */
export const FILE_MODE_TEXT: Record<TalonAutomationMode, string> = {
	off: "No file is collected or recorded, and one still being collected is cancelled.",
	shadow: "Would-have-run: every check runs and the file's path is recorded, but nothing is collected.",
	propose:
		"The file becomes a card on the alert and on the AI Analyst page's Approvals tab, with its path, and nothing is collected until a person approves it. While Talon's propose switch is off, it records what would have run, as shadow does.",
	auto: "Collected as the Talon service user, within the file caps, while level 2 itself runs on auto."
}

/** Shown while single files aren't approved for this CoPilot (one sentence per thought: no inline markup to space). */
export const FILES_NOT_APPROVED_TEXT =
	"Single-file collection isn't approved for this CoPilot yet, so no file is collected, whatever the mode. An admin approves it once, for every customer, with file_collection_approved on the Talon collection setting (PUT /api/talon/v2/settings/collections)."

export const GLOBS_TEXT =
	"One glob per line, a full path: * matches within a folder, ** any number of folders and ? one character. A file is collected only when a glob for its host's system matches its whole path. Keep them narrow: the paths come from the alert's data, which an attacker may have written."

/** talon-analyst's plan, "Links on the endpoint": Linux globs stay empty until links are refused there. */
export const LINUX_GLOBS_CAUTION =
	"Leave Linux empty for now. On Linux, Velociraptor follows links, so a link on the host can bring in a file that these globs and the list below would refuse."

export const NEVER_COLLECTED_TEXT =
	"Never collected, whatever the globs allow: credentials, keys and certificates, registry hives, browser stores, memory, swap and crash dumps, Wi-Fi and VPN profiles, setup answer files, NTFS metadata and the agents' own configuration."

export const NEVER_COLLECTED_HELP =
	"A folder counts with everything in it, wherever it is in the path unless it says otherwise; a name counts on the file itself. * is any run of characters, and upper and lower case are the same."

/**
 * CoPilot's deny list for automated files, entry by entry. `backend/tests/test_talon_file_paths.py`
 * reads this constant and fails unless it lists exactly what `talon_file_paths.py` refuses.
 */
export const NEVER_COLLECTED: Record<
	"both" | TalonAutomationFileOs,
	readonly { what: string; patterns: readonly string[] }[]
> = {
	both: [
		{ what: "Folders of secrets", patterns: [".ssh", ".gnupg", ".aws", ".azure", "gcloud", ".kube", ".docker"] },
		{
			what: "Keys and certificates",
			patterns: [
				"*.pem",
				"*.key",
				"*.pfx",
				"*.p12",
				"*.ppk",
				"*.kdbx",
				"*.keytab",
				"id_rsa*",
				"id_dsa*",
				"id_ecdsa*",
				"id_ed25519*"
			]
		},
		{
			what: "Browser stores",
			patterns: ["Login Data*", "Cookies*", "Web Data*", "Local State", "key3.db", "key4.db", "logins.json"]
		},
		{
			what: "Other credentials and agent configuration",
			patterns: [
				"*.ovpn",
				".netrc",
				"_netrc",
				".pgpass",
				".git-credentials",
				"client.keys",
				"*.writeback.yaml",
				"client.config.yaml"
			]
		},
		{ what: "Crash dumps", patterns: ["*.dmp", "*.mdmp", "*.hdmp"] }
	],
	windows: [
		{
			what: "Registry hives and the domain database",
			patterns: [
				"Windows\\System32\\config",
				"Windows\\NTDS",
				"NTUSER.DAT*",
				"UsrClass.dat*",
				"SAM",
				"SECURITY",
				"SYSTEM",
				"NTDS.dit"
			]
		},
		{
			what: "Credential, Wi-Fi and SSH folders",
			patterns: [
				"Microsoft\\Protect",
				"Microsoft\\Credentials",
				"Microsoft\\Vault",
				"Microsoft\\Crypto",
				"Microsoft\\Wlansvc\\Profiles",
				"ProgramData\\ssh"
			]
		},
		{ what: "Memory", patterns: ["pagefile.sys", "hiberfil.sys", "swapfile.sys"] },
		{ what: "Setup answer files", patterns: ["unattend.xml", "autounattend.xml", "sysprep.xml", "sysprep.inf"] },
		{
			what: "NTFS metadata, at the drive's root only",
			patterns: [
				"$Extend",
				"$MFT",
				"$MFTMirr",
				"$LogFile",
				"$Volume",
				"$AttrDef",
				"$Bitmap",
				"$Boot",
				"$BadClus",
				"$Secure",
				"$UpCase"
			]
		},
		{
			what: "The agents' folders",
			patterns: ["Program Files\\Velociraptor", "Program Files\\ossec-agent", "Program Files (x86)\\ossec-agent"]
		}
	],
	linux: [
		{
			what: "System folders, at the root only",
			patterns: ["proc", "sys", "dev", "run", "var/run", "var/lock"]
		},
		{
			what: "Accounts and sudo",
			patterns: [
				"etc/shadow*",
				"etc/gshadow*",
				"etc/security/opasswd",
				"etc/sudoers",
				"etc/sudoers.d",
				"var/lib/sss"
			]
		},
		{
			what: "Host keys and certificates",
			patterns: ["etc/ssh/ssh_host_*", "etc/ssl/private", "etc/pki/tls/private"]
		},
		{
			what: "Wi-Fi and VPN profiles",
			patterns: ["etc/NetworkManager/system-connections", "etc/wpa_supplicant"]
		},
		{
			what: "Swap and crash dumps",
			patterns: [
				"swapfile",
				"swap.img",
				"core",
				"var/crash",
				"var/lib/systemd/coredump",
				"var/lib/apport/coredump"
			]
		},
		{ what: "The agents' configuration", patterns: ["var/ossec/etc", "etc/velociraptor"] }
	]
}

// ── the globs typed ──────────────────────────────────────────────────────────

/** At most this many globs per OS, each at most this many characters (CoPilot's `BAD_GLOBS`). */
export const MAX_GLOBS = 32
const MAX_GLOB = 512

/**
 * Control, format, surrogate, private-use and unassigned characters, line and paragraph separators,
 * and the five letters Velociraptor's case mapping turns into ASCII ones.
 */
const REFUSED_CHARACTER = /[\p{C}\p{Zl}\p{Zp}\u017F\u212A\u212B\u0130\u0131]/u

/**
 * Why CoPilot would refuse a glob (its `talon_file_paths.valid_glob`), as the words after "Line 2 <the glob>";
 * null when it wouldn't. Only to say which line is wrong, and why, before a save CoPilot refuses as a
 * whole. The shared path vectors (`backend/tests/fixtures/talon_file_path_vectors.json`) run on it too.
 */
export function globProblem(os: TalonAutomationFileOs, glob: string): string | null {
	const windows = os === "windows"
	const separator = windows ? "\\" : "/"
	const path = windows ? glob.replaceAll("/", separator) : glob
	if (windows && !/^[A-Z]:\\/i.test(path)) return "must start with a drive, like C:\\"
	if (!windows && !path.startsWith(separator)) return "must start with /"
	if ([...glob].length > MAX_GLOB) return `is longer than ${MAX_GLOB} characters`
	if (REFUSED_CHARACTER.test(glob)) return "has an invisible or look-alike character"
	if (/[,"]/.test(glob)) return "has a comma or a double quote: write one glob per line, without quotes"
	if (/[[\]{}]/.test(glob)) return "has a bracket or a brace: the wildcards are *, ** and ?"
	if (windows && /[<>|]/.test(glob)) return "has <, > or |"
	if (!windows && glob.includes("\\")) return "has a backslash"
	if (glob.normalize("NFC") !== glob) return "isn't in Unicode's composed form (NFC): type its accented letters again"
	if (path.endsWith(separator)) return "ends with a separator: add a file name, * or **"
	const segments = path.slice(windows ? 3 : 1).split(separator)
	if (segments.some(segment => segment === "." || segment === "..")) return "has a . or .. folder"
	if (segments.some(segment => segment.includes("**") && segment !== "**")) {
		return "has ** inside a name: ** stands for whole folders, alone between separators"
	}
	if (windows && segments.some(segment => segment.includes(":"))) return "has a colon after the drive"
	if (windows && segments.some(segment => /~\d/.test(segment))) {
		return "has a short name, like PROGRA~1: write the full name"
	}
	return null
}

/** Level 2's files as the form holds them. */
export interface FilesForm {
	mode: TalonAutomationMode
	/** Each OS's globs as typed, one per line. */
	text: Record<TalonAutomationFileOs, string>
	/**
	 * The stored globs CoPilot refuses (`file_invalid_globs`) that the admin took off. Those are listed
	 * beside the box, never in it: a new line in one would turn a glob that never matches into two that do.
	 */
	removed: Record<TalonAutomationFileOs, string[]>
}

/** An OS's stored globs: those CoPilot matches with, and those its syntax refuses. */
export function storedGlobs(policy: TalonAutomationPolicy, os: TalonAutomationFileOs) {
	const stored = policy.file_allow_globs?.[os] ?? []
	const refused = policy.file_invalid_globs?.[os] ?? []
	return {
		valid: stored.filter(glob => !refused.includes(glob)),
		invalid: stored.filter(glob => refused.includes(glob))
	}
}

/** The form for the policy as read; null from a CoPilot before AP-6f, which has no file mode. */
export function filesForm(policy: TalonAutomationPolicy): FilesForm | null {
	if (policy.file_mode === undefined) return null
	const text = (os: TalonAutomationFileOs) => storedGlobs(policy, os).valid.join("\n")
	return {
		mode: policy.file_mode,
		text: { windows: text("windows"), linux: text("linux") },
		removed: { windows: [], linux: [] }
	}
}

/** The refused globs still stored for the OS once this form is saved. */
export function keptInvalid(policy: TalonAutomationPolicy, form: FilesForm, os: TalonAutomationFileOs): string[] {
	return storedGlobs(policy, os).invalid.filter(glob => !form.removed[os].includes(glob))
}

/** The box's globs, each with its line's number. White space around one is dropped, unless it is stored with it. */
function globLines(policy: TalonAutomationPolicy, form: FilesForm, os: TalonAutomationFileOs) {
	const { valid } = storedGlobs(policy, os)
	return form.text[os]
		.split("\n")
		.map((raw, index) => ({ line: index + 1, glob: valid.includes(raw) ? raw : raw.trim() }))
		.filter(({ glob }) => glob !== "")
}

/** Every glob a save would store. */
export function formGlobs(policy: TalonAutomationPolicy, form: FilesForm): Required<TalonAutomationFileGlobs> {
	const globs = (os: TalonAutomationFileOs) =>
		uniqueSorted([...globLines(policy, form, os).map(({ glob }) => glob), ...keptInvalid(policy, form, os)])
	return { windows: globs("windows"), linux: globs("linux") }
}

export interface GlobError {
	line: number
	glob: string
	/** The words after "Line 2 <the glob>" (`globProblem`). */
	problem: string
}

/** The box's lines CoPilot would refuse. A glob it already stores as valid never is one. */
export function globErrors(policy: TalonAutomationPolicy, form: FilesForm, os: TalonAutomationFileOs): GlobError[] {
	const { valid } = storedGlobs(policy, os)
	return globLines(policy, form, os).flatMap(({ line, glob }) => {
		const problem = valid.includes(glob) ? null : globProblem(os, glob)
		return problem ? [{ line, glob, problem }] : []
	})
}

/** Whether CoPilot would take the form's globs: no line it refuses, and no more than it stores. */
export function filesValid(policy: TalonAutomationPolicy, form: FilesForm): boolean {
	const globs = formGlobs(policy, form)
	return FILE_OSES.every(os => globs[os].length <= MAX_GLOBS && !globErrors(policy, form, os).length)
}

export function filesChanged(policy: TalonAutomationPolicy, form: FilesForm): boolean {
	return form.mode !== policy.file_mode || !sameGlobs(formGlobs(policy, form), policy.file_allow_globs)
}

/**
 * The form once the policy was read again (`after`) with an edit open on `before`: the stored mode and
 * globs with this admin's own edits applied. What they didn't touch is as stored now, so their save never
 * puts back a mode or a glob another admin just took away.
 */
export function rebaseFiles(
	before: TalonAutomationPolicy | null,
	form: FilesForm | null,
	after: TalonAutomationPolicy
): FilesForm | null {
	const rebased = filesForm(after)
	if (!rebased || !before || !form) return rebased
	if (form.mode !== before.file_mode) rebased.mode = form.mode
	const edited = formGlobs(before, form)
	for (const os of FILE_OSES) {
		const was = before.file_allow_globs?.[os] ?? []
		if (sameValues(was, after.file_allow_globs?.[os] ?? null)) {
			// The same globs: the box stays as typed, a half-written line included.
			rebased.text[os] = form.text[os]
			rebased.removed[os] = form.removed[os]
			continue
		}
		const added = edited[os].filter(glob => !was.includes(glob))
		const dropped = was.filter(glob => !edited[os].includes(glob))
		const { valid, invalid } = storedGlobs(after, os)
		rebased.text[os] = uniqueSorted([...valid.filter(glob => !dropped.includes(glob)), ...added]).join("\n")
		rebased.removed[os] = invalid.filter(glob => dropped.includes(glob))
	}
	return rebased
}

// ── the mode files run in ────────────────────────────────────────────────────

/** What level 2 runs as once `mode` is saved: auto is the gate's to give, and runs as propose until then (D104). */
function level2RunsAs(policy: TalonAutomationPolicy, mode: TalonAutomationMode): TalonAutomationMode {
	if (mode !== policy.level_2_mode) return mode === "auto" ? "propose" : mode
	return policy.level_gates?.find(gate => gate.level === 2)?.effective_mode ?? mode
}

/**
 * The mode a file runs in once the form is saved: the stricter of the file mode and level 2's
 * effective mode. CoPilot's own answer (`file_effective_mode`) while neither choice is edited.
 */
export function fileRunsAs(
	policy: TalonAutomationPolicy,
	level2Mode: TalonAutomationMode,
	fileMode: TalonAutomationMode
): TalonAutomationMode {
	if (policy.file_effective_mode && level2Mode === policy.level_2_mode && fileMode === policy.file_mode) {
		return policy.file_effective_mode
	}
	const level2 = level2RunsAs(policy, level2Mode)
	return MODE_RANK[fileMode] < MODE_RANK[level2] ? fileMode : level2
}

/** Why files run in a stricter mode than the one chosen; null when they run in it. */
export function runsAsText(mode: TalonAutomationMode, runsAs: TalonAutomationMode): string | null {
	if (runsAs === mode) return null
	if (runsAs === "off") return "Level 2 is off, so no file is collected or recorded."
	return `Runs as ${runsAs}: level 2 runs as ${runsAs}, and a file runs in the stricter of the two modes.`
}

// ── a file row in the Decisions list ─────────────────────────────────────────

/** Where a started file collection is, in words; null for a dry run or a start that never started. */
export function fileStateText(start: Pick<TalonAutomationStart, "file_state" | "file_sha256" | "code">): string | null {
	const code = start.code ? ` (${start.code})` : ""
	switch (start.file_state) {
		case null:
		case undefined:
			return null
		case "pending":
		case "finishing":
			return "Being collected"
		case "collected":
			return "Collected into the host's data store"
		case "not_found":
			return "Not collected: no such file on the host"
		case "too_large":
			return "Not collected: larger than 50 MB"
		case "mismatch":
			return `Discarded: what Velociraptor collected wasn't exactly this file${code}`
		case "failed":
			// Automation, files or the path was turned off before CoPilot had the file (talon-analyst plan AP-10).
			if (start.code === "FILE_STOPPED") return "Not collected: stopped, the settings no longer allowed it"
			return `Not collected: the collection failed${code}`
		case "deleted":
			// Retention also clears the collections that kept no file.
			return start.file_sha256 ? "Deleted after 30 days" : `Not collected${code}`
		default:
			return start.file_state
	}
}
