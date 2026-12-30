import type { CallbackDataParams } from "echarts/types/dist/shared"
import { describe, expect, it } from "vitest"
import {
	formatChartTooltipAxisFirst,
	formatChartTooltipAxisMultiSeries,
	formatChartTooltipAxisMultiSeriesFromParams,
	formatChartTooltipPieItem,
	formatChartTooltipTimeAxisFirst,
	formatChartTooltipWithMarker
} from "../chart-tooltip"

/**
 * ECharts puts a tooltip into the page as HTML. A slice's or a bar's name is often a log's own words (a
 * dashboard's user agents, URLs, file names), so hovering one must show it, never run it.
 */

const NAME = "<img src=x onerror=\"alert('x')\"> & co"
const item = {
	name: NAME,
	seriesName: NAME,
	value: 12,
	percent: 40,
	dataIndex: 0,
	color: "#123456"
} as unknown as CallbackDataParams

/** The tooltip as the browser reads it. */
function parsed(html: string): HTMLElement {
	const el = document.createElement("div")
	el.innerHTML = html
	return el
}

describe("chart tooltips", () => {
	it.each([
		["a pie", formatChartTooltipPieItem(item)],
		["bars and columns", formatChartTooltipAxisFirst([item])],
		[
			"lines",
			formatChartTooltipAxisMultiSeriesFromParams([item], {
				formatTitle: first => first.name,
				formatRow: () => ({ label: "", valueHtml: "12" })
			})
		],
		["a sparkline", formatChartTooltipTimeAxisFirst([{ ...item, value: [1, 12] }], { formatTime: () => NAME })],
		[
			"a marker and a title",
			formatChartTooltipWithMarker({ marker: undefined, color: "#123456", title: NAME, linesHtml: ["<b>12</b>"] })
		],
		[
			"a title and rows",
			formatChartTooltipAxisMultiSeries({
				title: NAME,
				rows: [{ marker: undefined, color: "#123456", label: NAME, valueHtml: "<b>12</b>" }]
			})
		]
	])("show the name in %s as text", (_what, html) => {
		const tooltip = parsed(html)
		expect(tooltip.querySelector("img")).toBeNull()
		expect(tooltip.textContent).toContain(NAME)
		expect(tooltip.textContent).toContain("12")
	})

	it("keep the parts a chart styles itself", () => {
		const tooltip = parsed(formatChartTooltipAxisMultiSeries({ titleHtml: "Mon · risk <b>80</b>", rows: [] }))
		expect(tooltip.querySelector("b")?.textContent).toBe("80")
	})
})
