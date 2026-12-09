/** A search and its summary send the same filters, the lists as repeated params (#1424, tags #1434). */
import type { InternalAxiosRequestConfig } from "axios"
import axios from "axios"
import { beforeEach, expect, it, vi } from "vitest"

vi.mock("@/stores/auth", () => ({
	useAuthStore: () => ({ userToken: null, refreshToken: vi.fn() })
}))

const { HttpClient } = await import("../http-client")
const { default: vulnerabilities } = await import("../endpoints/vulnerabilities")

const seen: URL[] = []

beforeEach(() => {
	seen.length = 0
	HttpClient.defaults.adapter = (config: InternalAxiosRequestConfig) => {
		seen.push(new URL(axios.getUri(config), "http://x"))
		return new Promise(() => {})
	}
})

async function sent(request: () => unknown) {
	void request()
	await vi.waitFor(() => expect(seen).toHaveLength(1))
	const [url] = seen.splice(0) as [URL]
	return { path: url.pathname.replace("/api", ""), query: decodeURIComponent(url.search) }
}

const FILTERS = {
	customer_codes: ["ACME", "GLOBEX"],
	criticality: ["Critical", "not_set"],
	tags: ["pci", "web-server=IIS"],
	epss_min: 0.1
}
const SENT =
	"?customer_codes=ACME&customer_codes=GLOBEX&criticality=Critical&criticality=not_set&tag=pci&tag=web-server=IIS&epss_min=0.1"

it("searches by CVE, in an order", async () => {
	expect(
		await sent(() => vulnerabilities.searchVulnerabilities({ ...FILTERS, sort_by: "criticality", group_by: "cve" }))
	).toEqual({
		path: "/vulnerabilities/search",
		query: `${SENT}&sort_by=criticality&group_by=cve&page=1&page_size=50&include_epss=true`
	})
})

it("summarizes everything the same filters match", async () => {
	expect(await sent(() => vulnerabilities.summarizeVulnerabilities(FILTERS))).toEqual({
		path: "/vulnerabilities/search/summary",
		query: SENT
	})
})
