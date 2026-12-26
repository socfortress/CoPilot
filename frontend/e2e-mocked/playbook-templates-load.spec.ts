import type { BrowserContext, ConsoleMessage, Page, Route } from "@playwright/test"
import fs from "node:fs"
import path from "node:path"
import process from "node:process"
import { fileURLToPath } from "node:url"
import { expect, test } from "@playwright/test"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * #1473 — playbook templates opened in the real playbook editor (`/playbooks`).
 *
 * Each template is opened the way an analyst does (Library, search its name, click its row), in one page session,
 * and must: render a card for every block, open at a readable zoom (70%, `LOAD_START_ZOOM`, for anything too large to
 * fit) with the Start block in sight near the top centre, lay no two cards over each other, log no error, and render
 * within `PLAYBOOK_LOAD_BUDGET_MS` (5 s). The largest is then zoomed with the wheel.
 *
 * The templates come from `PLAYBOOK_TEMPLATES_DIR` (a checkout of socfortress/CoPilot-Playbook-Templates; its
 * `windows/` and `linux/` folders are read) when set, else from `fixtures/playbook-templates/` (a small Windows, the
 * largest Windows and a Linux one). The block registry is `fixtures/playbook-node-types.json`, the backend's own
 * `GET /api/playbooks/node-types` answer with every requirement ready.
 *
 *   PLAYBOOK_TEMPLATES_DIR=../../CoPilot-Playbook-Templates pnpm test:e2e:mocked playbook-templates-load
 */

const HERE = path.dirname(fileURLToPath(import.meta.url))
const FIXTURES = path.join(HERE, "fixtures")
const LOAD_BUDGET_MS = Number(process.env.PLAYBOOK_LOAD_BUDGET_MS ?? 5_000)
const LOAD_START_ZOOM = 0.7
const FIT_MAX_ZOOM = 1
const FIT_PADDING = 0.15
const LOAD_START_TOP = 48
/**
 * A full-HD analyst screen. At the suite's 1440x900 the docked Build and Data panes leave the canvas about 240 px wide,
 * too narrow to say anything about a fit.
 */
const VIEWPORT = { width: 1920, height: 1080 }
/**
 * The analyst frontend fetches icons it hasn't bundled from api.iconify.design; this spec lets nothing leave the
 * machine, so those fetches fail and @iconify/vue logs each one. That is the test's isolation, not the editor's error.
 */
const OFFLINE_NOISE = /^console: Failed to load icon /
const LOCAL_HOSTS = ["127.0.0.1", "localhost"]

/** A resource on another host that the spec refused to fetch (the browser logs it as failed). */
function offlineResource(msg: ConsoleMessage): boolean {
	if (!msg.text().startsWith("Failed to load resource")) return false
	try {
		return !LOCAL_HOSTS.includes(new URL(msg.location().url).hostname)
	} catch {
		return false
	}
}

interface TemplateGraph {
	nodes: { id: string; type: string; position?: { x: number; y: number } }[]
	edges: { source: string; target: string }[]
	meta?: unknown
}
interface TemplateFile {
	slug: string
	name: string
	description: string
	tags: string[]
	graph: TemplateGraph
	file: string
}

function jsonFiles(dir: string): string[] {
	if (!fs.existsSync(dir)) return []
	return fs
		.readdirSync(dir, { withFileTypes: true })
		.flatMap(e => (e.isDirectory() ? jsonFiles(path.join(dir, e.name)) : e.name.endsWith(".json") ? [path.join(dir, e.name)] : []))
		.sort()
}

function readTemplates(): TemplateFile[] {
	const fromEnv = process.env.PLAYBOOK_TEMPLATES_DIR
	const root = fromEnv ? path.resolve(fromEnv) : path.join(FIXTURES, "playbook-templates")
	const files = fromEnv ? [...jsonFiles(path.join(root, "windows")), ...jsonFiles(path.join(root, "linux"))] : jsonFiles(root)
	if (!files.length) throw new Error(`No template under ${root}`)
	return files.map(file => {
		const t = JSON.parse(fs.readFileSync(file, "utf8")) as Omit<TemplateFile, "file">
		return { ...t, file: path.relative(root, file).replaceAll("\\", "/") }
	})
}

const TEMPLATES = readTemplates()
const NODE_TYPES = JSON.parse(fs.readFileSync(path.join(FIXTURES, "playbook-node-types.json"), "utf8")) as unknown

function summary(t: TemplateFile) {
	return {
		id: `template:${t.slug}`,
		name: t.name,
		description: t.description,
		tags: t.tags,
		customer_code: null,
		source: "socfortress",
		source_repo: "socfortress/CoPilot-Playbook-Templates",
		source_path: path.posix.dirname(t.file),
		enabled: true,
		is_template: true,
		node_count: t.graph.nodes.length,
		suggested: false,
		detection_match: false,
		created_by: null,
		updated_at: null,
		used_by: 0,
		requires_shuffle_apps: [],
		shuffle_missing_apps: null,
		shuffle_available: null,
		requires_shuffle_categories: [],
		shuffle_missing_categories: null,
		unavailable_types: []
	}
}

function json(route: Route, body: unknown, status = 200) {
	return route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })
}

async function installPlaybooksBackend(context: BrowserContext) {
	await installMockBackend(context)
	// nothing leaves the machine: fonts, images or anything else the page would fetch from elsewhere
	await context.route(
		url => !LOCAL_HOSTS.includes(url.hostname),
		route => route.abort()
	)
	const bySlug = new Map(TEMPLATES.map(t => [`template:${t.slug}`, t]))
	await context.route(
		url => url.pathname.startsWith("/api/playbooks"),
		async route => {
			const rest = new URL(route.request().url()).pathname.replace(/^\/api\/playbooks/, "")
			const ok = { success: true, message: "" }
			if (rest === "/node-types") return json(route, NODE_TYPES)
			if (rest === "/library") return json(route, { ...ok, playbooks: [], templates: TEMPLATES.map(summary) })
			if (rest.startsWith("/library/")) {
				const t = bySlug.get(decodeURIComponent(rest.slice("/library/".length)))
				if (!t) return json(route, { success: false, message: "Not found" }, 404)
				return json(route, { ...ok, playbook: { ...summary(t), graph: t.graph } })
			}
			if (rest === "/runs") return json(route, { ...ok, runs: [], next_cursor: null, has_more: false })
			if (rest === "/approvals") return json(route, { ...ok, approvals: [], prompts: [], empty_reason: null, truncated: false })
			if (rest === "/velociraptor/artifacts") return json(route, { ...ok, artifacts: [], source: "live", degraded: false })
			if (rest === "/copilot-actions") return json(route, { ...ok, actions: [], status: "ok", total: 0 })
			if (rest === "/pickers") {
				return json(route, { ...ok, customer_code: "", event_sources: [], assignees: [], tags: [], truncated: [], unavailable: [] })
			}
			if (rest === "/shuffle/status") return json(route, { ...ok, available: false, reason: "Shuffle isn't set up." })
			if (rest === "/template-sources") return json(route, { ...ok, sources: [], builtin_count: 0 })
			if (rest === "/validate") return json(route, { ...ok, valid: true, issues: [] })
			return json(route, { success: false, message: "Not mocked" }, 404)
		}
	)
}

/** What the page logged: errors fail a test, Vue warnings are only reported. */
interface Logged {
	errors: string[]
	warnings: string[]
}

function watchLogs(page: Page, logged: Logged) {
	page.on("console", (msg: ConsoleMessage) => {
		if (msg.type() === "error") {
			const text = `console: ${msg.text()}`
			if (OFFLINE_NOISE.test(text) || offlineResource(msg)) return
			logged.errors.push(`${text}${msg.location().url ? ` (${msg.location().url})` : ""}`)
		}
		else if (msg.type() === "warning" && msg.text().includes("[Vue warn]")) {
			logged.warnings.push(msg.text().slice(0, 300))
		}
	})
	page.on("pageerror", err => logged.errors.push(`pageerror: ${err.message}`))
}

interface Box {
	id: string
	x: number
	y: number
	w: number
	h: number
}
interface CanvasState {
	zoom: number
	canvas: { x: number; y: number; w: number; h: number }
	cards: Box[]
	start: Box | null
}

/** The canvas as drawn: Vue Flow's zoom, the canvas element's box and every node's box, in screen pixels. */
function canvasState(page: Page): Promise<CanvasState> {
	return page.evaluate(() => {
		const pane = document.querySelector<HTMLElement>(".vue-flow__transformationpane")
		const m = pane ? new DOMMatrixReadOnly(getComputedStyle(pane).transform) : null
		const flow = (document.querySelector<HTMLElement>(".vue-flow") ?? document.body).getBoundingClientRect()
		const box = (el: Element): Box => {
			const r = el.getBoundingClientRect()
			return { id: el.getAttribute("data-id") ?? "", x: r.x, y: r.y, w: r.width, h: r.height }
		}
		const cards = [...document.querySelectorAll(".vue-flow__node")].map(box)
		return {
			zoom: m ? m.a : Number.NaN,
			canvas: { x: flow.x, y: flow.y, w: flow.width, h: flow.height },
			cards,
			start: cards.find(c => c.id === "__start__") ?? null
		}
	})
}

/** Waits until Vue Flow's viewport has stopped moving (the fit after a load comes once the cards are measured). */
async function viewportSettled(page: Page, quietMs = 600, timeoutMs = 12_000) {
	const end = Date.now() + timeoutMs
	let last = ""
	let since = Date.now()
	while (Date.now() < end) {
		const now = await page.evaluate(() => {
			const pane = document.querySelector<HTMLElement>(".vue-flow__transformationpane")
			const nodes = [...document.querySelectorAll<HTMLElement>(".vue-flow__node")].map(n => n.style.transform).join("|")
			return `${pane ? getComputedStyle(pane).transform : ""}#${nodes.length}:${nodes.slice(0, 2000)}`
		})
		if (now !== last) {
			last = now
			since = Date.now()
		} else if (Date.now() - since >= quietMs) {
			return
		}
		await page.waitForTimeout(100)
	}
	throw new Error("The canvas kept moving")
}

function overlaps(cards: Box[], tolerance = 1): string[] {
	const out: string[] = []
	const sorted = [...cards].sort((a, b) => a.x - b.x)
	for (const [i, a] of sorted.entries()) {
		for (const b of sorted.slice(i + 1)) {
			if (b.x >= a.x + a.w - tolerance) break
			const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)
			const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)
			if (ox > tolerance && oy > tolerance) out.push(`${a.id} × ${b.id} (${ox.toFixed(0)}×${oy.toFixed(0)} px)`)
		}
	}
	return out
}

/** The zoom the load's fit should land on (canvasFit.fitViewport): the fit, at most 100%, at least 70%. */
function expectedZoom(s: CanvasState): number {
	const xs = s.cards.filter(c => c.w > 0 && c.h > 0)
	const minX = Math.min(...xs.map(c => c.x))
	const minY = Math.min(...xs.map(c => c.y))
	const bw = (Math.max(...xs.map(c => c.x + c.w)) - minX) / s.zoom
	const bh = (Math.max(...xs.map(c => c.y + c.h)) - minY) / s.zoom
	const pad = 1 + FIT_PADDING
	const fit = Math.min(s.canvas.w / (bw * pad), s.canvas.h / (bh * pad))
	return Math.max(Math.min(fit, FIT_MAX_ZOOM), LOAD_START_ZOOM)
}

interface Timing {
	slug: string
	blocks: number
	/** From the click on the library row to every card on the canvas with a size. */
	ms: number
	/** From the click to the viewport's or the Start block's last move (the fit after the cards are measured). */
	fitMs: number
	/** From the click to the end of the last frame that came over 100 ms late (the main thread busy). */
	busyMs: number
}

interface LoadClock {
	clickAt: number
	renderedAt: number
	lastMoveAt: number
	lastLongFrameAt: number
	unsaved: boolean
}

/**
 * Times a load in the page itself (performance.now on animation frames), so a busy main thread doesn't stretch the
 * measure the way polling it from the test would: the click on the row, the first frame with every card drawn and
 * sized, and the viewport's last move. Also notes an "unsaved changes" confirmation.
 */
function armLoadClock(page: Page, expected: number) {
	return page.evaluate(n => {
		const clock: LoadClock = { clickAt: 0, renderedAt: 0, lastMoveAt: 0, lastLongFrameAt: 0, unsaved: false }
		;(window as unknown as { __pbLoad: LoadClock }).__pbLoad = clock
		let lastTransform: string | null = null
		let lastFrame = 0
		document.addEventListener("click", () => (clock.clickAt = performance.now()), { capture: true, once: true })
		const tick = () => {
			const now = performance.now()
			if (clock.clickAt) {
				const pane = document.querySelector<HTMLElement>(".vue-flow__transformationpane")
				const start = document.querySelector<HTMLElement>('.vue-flow__node[data-id="__start__"]')
				const transform = `${pane ? getComputedStyle(pane).transform : ""} ${start?.style.transform ?? ""}`
				if (lastFrame && now - lastFrame > 100) clock.lastLongFrameAt = now
				if (lastTransform !== null && transform !== lastTransform) clock.lastMoveAt = now
				lastTransform = transform
				if (!clock.renderedAt) {
					const cards = [...document.querySelectorAll<HTMLElement>(".vue-flow__node-playbook")]
					if (cards.length === n && cards.every(c => c.offsetWidth > 0 && c.offsetHeight > 0)) clock.renderedAt = now
				}
				if ([...document.querySelectorAll(".n-dialog")].some(d => d.textContent?.includes("You have unsaved changes"))) clock.unsaved = true
				if (!clock.lastMoveAt) clock.lastMoveAt = clock.clickAt
				if (!clock.lastLongFrameAt) clock.lastLongFrameAt = clock.clickAt
			}
			lastFrame = now
			if (!clock.clickAt || now - clock.clickAt < 30_000) requestAnimationFrame(tick)
		}
		requestAnimationFrame(tick)
	}, expected)
}

function readClock(page: Page): Promise<LoadClock> {
	return page.evaluate(() => ({ ...(window as unknown as { __pbLoad: LoadClock }).__pbLoad }))
}
const timings: Timing[] = []

let context: BrowserContext
let page: Page
const logged: Logged = { errors: [], warnings: [] }

test.describe("playbook templates in the editor", () => {
	test.beforeAll(async ({ browser }, testInfo) => {
		context = await browser.newContext({ baseURL: testInfo.project.use.baseURL, viewport: VIEWPORT })
		await installPlaybooksBackend(context)
		page = await context.newPage()
		watchLogs(page, logged)
		await signIn(page)
		await page.goto("/playbooks")
		await expect(page.locator('[data-rb-fold="library"]')).toBeVisible({ timeout: 60_000 })
		await expect(page.locator(".vue-flow__node-terminal").first()).toBeAttached()
	})

	test.afterAll(async () => {
		const slowest = [...timings].sort((a, b) => b.ms - a.ms).slice(0, 10)
		const lines = [`Loaded ${timings.length} template(s); slowest:`]
		for (const t of slowest) {
			const ms = (n: number) => `${String(n).padStart(6)} ms`
			lines.push(`  render ${ms(t.ms)}  fit ${ms(t.fitMs)}  busy ${ms(t.busyMs)}  ${String(t.blocks).padStart(4)} blocks  ${t.slug}`)
		}
		const warns = [...new Set(logged.warnings)]
		if (warns.length) lines.push(`Vue warnings (${warns.length} distinct):`, ...warns.slice(0, 10).map(w => `  ${w}`))
		// the reporter's own output, so a run of the whole repo ends on its slowest loads
		process.stdout.write(`\n${lines.join("\n")}\n`)
		await context?.close()
	})

	for (const t of TEMPLATES) {
		test(`${t.slug} (${t.graph.nodes.length} blocks)`, async () => {
			logged.errors.length = 0
			await page.locator('[data-rb-fold="library"]').click()
			const search = page.getByPlaceholder("Search templates and playbooks")
			await expect(search).toBeVisible()
			await search.fill(t.name)
			const row = page.getByRole("button", { name: `Load ${t.name}`, exact: true })
			await expect(row).toBeVisible()

			const expected = t.graph.nodes.length
			await armLoadClock(page, expected)
			await row.click()
			await page.waitForFunction(() => {
				const clock = (window as unknown as { __pbLoad: LoadClock }).__pbLoad
				return clock.renderedAt > 0 || clock.unsaved
			}, undefined, { polling: 100, timeout: 30_000 })
			// an untouched template replaces another without asking: a confirm here means the last load left it "unsaved"
			const clock = await readClock(page)
			expect(clock.unsaved, "opening a template asked to discard unsaved changes").toBe(false)

			await viewportSettled(page)
			const settled = await readClock(page)
			const ms = Math.round(clock.renderedAt - clock.clickAt)
			timings.push({
				slug: t.slug,
				blocks: expected,
				ms,
				fitMs: Math.round(settled.lastMoveAt - settled.clickAt),
				busyMs: Math.round(settled.lastLongFrameAt - settled.clickAt)
			})
			const s = await canvasState(page)

			expect.soft(logged.errors, "console and page errors").toEqual([])
			expect.soft(s.cards.filter(c => c.id !== "__start__" && c.id !== "__end__").length, "a card per block").toBe(expected)
			expect.soft(s.start, "the Start block is drawn").not.toBeNull()

			const zoom = expectedZoom(s)
			expect.soft(s.zoom, `zoom (expected ${zoom.toFixed(3)})`).toBeCloseTo(zoom, 2)
			if (zoom === LOAD_START_ZOOM) expect.soft(s.zoom, "a playbook too large to fit opens at 70%").toBeCloseTo(LOAD_START_ZOOM, 3)

			if (s.start) {
				const st = s.start
				const c = s.canvas
				const inside = st.x >= c.x - 1 && st.y >= c.y - 1 && st.x + st.w <= c.x + c.w + 1 && st.y + st.h <= c.y + c.h + 1
				expect.soft(inside, `Start is inside the canvas (${JSON.stringify(st)} in ${JSON.stringify(c)})`).toBe(true)
				const centre = (st.x + st.w / 2 - c.x) / c.w
				expect.soft(centre, "Start is near the canvas's horizontal centre").toBeGreaterThan(0.3)
				expect.soft(centre, "Start is near the canvas's horizontal centre").toBeLessThan(0.7)
				const top = st.y - c.y
				expect.soft(top, "Start is near the canvas's top").toBeLessThan(c.h / 2)
				// a playbook taller than the canvas opens on Start, LOAD_START_TOP below the top; one that fits is centred
				const graphTop = Math.min(...s.cards.map(card => card.y))
				const graphHeight = Math.max(...s.cards.map(card => card.y + card.h)) - graphTop
				if (zoom === LOAD_START_ZOOM && graphHeight > c.h) {
					expect.soft(Math.abs(top - LOAD_START_TOP), `a tall playbook opens with Start ${LOAD_START_TOP}px from the top`).toBeLessThan(6)
				}
			}

			expect.soft(overlaps(s.cards), "cards drawn over each other").toEqual([])
			expect.soft(ms, `rendered within ${LOAD_BUDGET_MS} ms`).toBeLessThan(LOAD_BUDGET_MS)
		})
	}

	test("the largest template zooms with the wheel without errors", async () => {
		const largest = TEMPLATES.reduce((a, b) => (b.graph.nodes.length > a.graph.nodes.length ? b : a))
		logged.errors.length = 0
		await page.locator('[data-rb-fold="library"]').click()
		await page.getByPlaceholder("Search templates and playbooks").fill(largest.name)
		await page.getByRole("button", { name: `Load ${largest.name}`, exact: true }).click()
		await expect(page.locator(".vue-flow__node-playbook")).toHaveCount(largest.graph.nodes.length, { timeout: 30_000 })
		await viewportSettled(page)
		const before = (await canvasState(page)).zoom

		const canvas = await page.locator(".vue-flow").boundingBox()
		if (!canvas) throw new Error("The canvas has no box")
		await page.mouse.move(canvas.x + canvas.width / 2, canvas.y + canvas.height / 2)
		for (const dy of [-120, -120, -120, 120, 120, 120, 120, 120, 120]) {
			await page.mouse.wheel(0, dy)
			await page.waitForTimeout(120)
		}
		await viewportSettled(page)
		const after = await canvasState(page)
		expect(after.zoom).not.toBeCloseTo(before, 3)
		expect(after.cards.filter(c => c.id !== "__start__" && c.id !== "__end__")).toHaveLength(largest.graph.nodes.length)
		expect(logged.errors).toEqual([])
	})
})
