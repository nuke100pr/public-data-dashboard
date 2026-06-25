import { useMemo } from "react";
import type { Series } from "../services/api";
import { EChart, PALETTE, rupeeAxis } from "./EChart";

// Modal price lines per market; with one market, the min–max range is drawn as a band.
// Periods without a report are gaps (connectNulls: false) — never drawn as zero.
export function PriceHistoryChart({ series, grain }: { series: Series[]; grain: string }) {
  const option = useMemo(() => {
    const periods = Array.from(new Set(series.flatMap((s) => s.points.map((p) => p.period)))).sort();
    const byMarket = series.map((s) => new Map(s.points.map((p) => [p.period, p])));
    const lines = series.map((s, i) => ({
      name: `${s.market} (${s.district})`,
      type: "line",
      showSymbol: grain !== "day",
      connectNulls: false,
      data: periods.map((d) => byMarket[i].get(d)?.modal_price ?? null),
      lineStyle: { width: 2 },
    }));
    const band = series.length === 1 ? [
      { name: "Minimum", type: "line", stack: "range", symbol: "none", lineStyle: { opacity: 0 },
        data: periods.map((d) => byMarket[0].get(d)?.min_price ?? null), connectNulls: false, tooltip: { show: true } },
      { name: "Min–max range", type: "line", stack: "range", symbol: "none", lineStyle: { opacity: 0 },
        areaStyle: { color: PALETTE[0], opacity: 0.15 }, connectNulls: false,
        data: periods.map((d) => {
          const p = byMarket[0].get(d);
          return p && p.max_price !== null && p.min_price !== null ? p.max_price - p.min_price : null;
        }) },
    ] : [];
    return {
      tooltip: {
        trigger: "axis",
        valueFormatter: (v: number | null) => (v === null || v === undefined ? "not reported" : `₹${Math.round(v).toLocaleString("en-IN")}`),
      },
      legend: { top: 0, type: "scroll" },
      grid: { left: 70, right: 20, top: 40, bottom: 70 },
      xAxis: { type: "category", data: periods, boundaryGap: false },
      yAxis: rupeeAxis,
      dataZoom: [{ type: "inside" }, { type: "slider", height: 20, bottom: 10 }],
      series: [...band, ...lines],
    };
  }, [series, grain]);
  return <EChart option={option} label="Price history chart; the table below lists the same values" />;
}
