/**
 * RB-40: the critical-asset confirmation compares the re-typed hostname the way the server does (executor.py strips
 * both the queued hostname and the typed name with Python's str.strip(), then lowers them), so a host recorded with
 * whitespace around it can be confirmed; the modal shows the stripped name, and the recorded one with its whitespace
 * marked. A drift pin reads executor.py's comparison.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { approveParams } from "@/api/endpoints/playbooks"
import { criticalHostView, hostnameConfirmed, serverStrip } from "../approvals"
import builderSrc from "../useBuilder.ts?raw"

const PY_ISSPACE = [
	0x09,
0x0A,
0x0B,
0x0C,
0x0D,
0x1C,
0x1D,
0x1E,
0x1F,
0x20,
0x85,
0xA0,
0x1680,
	0x2000,
0x2001,
0x2002,
0x2003,
0x2004,
0x2005,
0x2006,
0x2007,
0x2008,
0x2009,
0x200A,
	0x2028,
0x2029,
0x202F,
0x205F,
0x3000
]

describe("hostnameConfirmed compares as the server does (RB-40)", () => {
	it("accepts a host recorded with whitespace around it", () => {
		expect(hostnameConfirmed("DC01", "DC01 ")).toBe(true)
		expect(hostnameConfirmed("dc01", "\tDC01\n")).toBe(true)
		expect(hostnameConfirmed("DC01 ", " DC01\u3000")).toBe(true)
		expect(hostnameConfirmed("dc01", "\x1CDC01\x85")).toBe(true)
	})

	it("keeps a BOM, as Python's strip does", () => {
		expect(hostnameConfirmed("dc01", "dc01\uFEFF")).toBe(false)
		expect(hostnameConfirmed("\uFEFFdc01", "dc01")).toBe(false)
	})

	it("never matches an empty stripped host", () => {
		expect(hostnameConfirmed("", "   ")).toBe(false)
		expect(hostnameConfirmed("x", "\n")).toBe(false)
	})
})

describe("serverStrip and criticalHostView (RB-40)", () => {
	it("strips exactly the 29 str.isspace() code points", () => {
		expect(PY_ISSPACE).toHaveLength(29)
		for (const cp of PY_ISSPACE) {
			const c = String.fromCodePoint(cp)
			expect(serverStrip(`${c}a${c}`), cp.toString(16)).toBe("a")
		}
		for (const cp of [0xFEFF, 0x200B, 0x180E]) {
			const c = String.fromCodePoint(cp)
			expect(serverStrip(`${c}a${c}`), cp.toString(16)).toBe(`${c}a${c}`)
		}
		// only the ends: whitespace inside the name stays
		expect(serverStrip("  DC 01  ")).toBe("DC 01")
	})

	it("splits the recorded host into the name to type and its marked whitespace", () => {
		expect(criticalHostView("DC01 \n")).toEqual({ name: "DC01", lead: "", trail: "⟨U+0020⟩⟨U+000A⟩" })
		expect(criticalHostView("\tDC01")).toEqual({ name: "DC01", lead: "⟨U+0009⟩", trail: "" })
		expect(criticalHostView("DC01")).toEqual({ name: "DC01", lead: "", trail: "" })
		expect(criticalHostView("  ").name).toBe("")
	})
})

describe("the server's rule, pinned (RB-40)", () => {
	it("executor.py strips the queued hostname and compares the stripped, lowered names", () => {
		const src = readFileSync(join(__dirname, "../../../../../backend/app/playbooks/services/executor.py"), "utf-8").replace(/\r\n/g, "\n")
		expect(src).toContain(`target_host = str(pending_inputs.get("hostname") or "").strip()`)
		const uses = src.match(/confirm_hostname\.[^\n]*/g) ?? []
		const compares = uses.filter(u => u.includes("!=") || u.includes("=="))
		expect(compares.length).toBeGreaterThanOrEqual(2)
		for (const c of compares) expect(c).toContain("confirm_hostname.strip().lower() != target_host.lower()")
	})
})

describe("the builder and the modal use it (RB-40)", () => {
	it("confirmCritical sends the typed name stripped as the server strips it", () => {
		expect(builderSrc).toContain("const typed = serverStrip(criticalTyped.value)")
		expect(builderSrc).not.toContain("criticalTyped.value.trim()")
	})

	it("the modal shows the stripped name, the recorded one marked, and describes the box with both", () => {
		const vue = readFileSync(join(__dirname, "../ResponseBuilder.vue"), "utf-8").replace(/\r\n/g, "\n")
		expect(vue).toContain("{{ visibleText(critHost.name) }}")
		expect(vue).toContain(`data-testid="rb-crit-ws"`)
		expect(vue).toContain("{{ critHost.lead }}{{ visibleText(critHost.name) }}{{ critHost.trail }}")
		expect(vue).toContain("'aria-describedby': critDescribedBy")
		expect(vue).not.toContain("visibleText(criticalConfirm?.host)")
	})
})

describe("the approve request carries the name as stripped (RB-40)", () => {
	it("sends the stripped name as given: a BOM the server keeps is never trimmed away", () => {
		expect(approveParams({ confirmHostname: serverStrip("dc01\uFEFF \n") })).toEqual({ self_approve: false, confirm_hostname: "dc01\uFEFF" })
		expect(approveParams({ confirmHostname: serverStrip(" DC01\u3000") })).toEqual({ self_approve: false, confirm_hostname: "DC01" })
		// nothing typed: no confirm_hostname
		expect(approveParams({ confirmHostname: "  " })).toEqual({ self_approve: false })
		expect(approveParams({})).toEqual({ self_approve: false })
	})
})
