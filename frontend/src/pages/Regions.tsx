import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { EChart, rupeeAxis } from "../charts/EChart";
import { Card, Empty, ErrorBox, Loading, SourcePanel } from "../components/common";
import { CommoditySearch, DateRangeFilter } from "../filters/Filters";
import { useSelection } from "../filters/useSelection";
import { api, fmtPrice, type Envelope, type RegionRow } from "../services/api";

interface TrendRow { region_id: number; region: string; month_start: string; mean_of_market_means: number | null; pct_change_mom: number | null }

export function Regions() {
  const [sel, update] = useSelection();
  const [drill, setDrill] = useState<RegionRow | null>(null);
  const level = drill ? "district" : "state";
  const q = useQuery({
    queryKey: ["regions", sel.commodity, level, drill?.region_id, sel.from, sel.to], enabled: !!sel.commodity,
    queryFn: () => api.get<Envelope<RegionRow[]>>("/prices/regions", { commodity_id: sel.commodity, level, state_id: drill?.region_id, from: sel.from, to: sel.to }),
  });
  const top = (q.data?.data ?? []).slice(0, 5).map((r) => r.region_id);
  const trend = useQuery({
    queryKey: ["region-trend", sel.commodity, top.join(","), sel.from, sel.to], enabled: !!sel.commodity && !drill && top.length > 0,
    queryFn: () => api.get<Envelope<TrendRow[]>>("/prices/regions/trend", { commodity_id: sel.commodity, state_ids: top, from: sel.from, to: sel.to }),
  });
  const bar = useMemo(() => {
    const d = q.data?.data ?? [];
    return {
      tooltip: { trigger: "axis", valueFormatter: (v: number) => fmtPrice(v) },
      grid: { left: 150, right: 30, top: 20, bottom: 30 },
      yAxis: { type: "category", data: d.map((r) => `${r.region} (${r.market_count})`), inverse: true },
      xAxis: { ...rupeeAxis, scale: false },   // bars must start at zero, or lengths mislead
      series: [
        { name: "Mean across markets", type: "bar", data: d.map((r) => r.mean_of_market_means) },
        { name: "Median", type: "scatter", symbol: "diamond", symbolSize: 10, data: d.map((r) => r.median) },
        { name: "Middle 50% of markets", type: "custom", renderItem: (_: unknown, api: { value: (i: number) => number; coord: (v: [number, number]) => number[] }) => {
            const [lo, hi, y] = [api.value(0), api.value(1), api.value(2)];
            const a = api.coord([lo, y]); const b = api.coord([hi, y]);
            return { type: "line", shape: { x1: a[0], y1: a[1], x2: b[0], y2: b[1] }, style: { stroke: "#333", lineWidth: 2 } };
          }, encode: { x: [0, 1], y: 2 }, data: d.map((r, i) => [r.p25, r.p75, i]) },
      ],
    };
  }, [q.data]);
  const line = useMemo(() => {
    const rows = trend.data?.data ?? [];
    const months = Array.from(new Set(rows.map((r) => r.month_start))).sort();
    const regions = Array.from(new Set(rows.map((r) => r.region)));
    return {
      tooltip: { trigger: "axis", valueFormatter: (v: number | null) => (v == null ? "not reported" : fmtPrice(v)) },
      legend: { top: 0 }, grid: { left: 70, right: 20, top: 40, bottom: 30 },
      xAxis: { type: "category", data: months }, yAxis: rupeeAxis,
      series: regions.map((name) => ({ name, type: "line", connectNulls: false,
        data: months.map((m) => rows.find((r) => r.region === name && r.month_start === m)?.mean_of_market_means ?? null) })),
    };
  }, [trend.data]);
  return (
    <div className="page">
      <h1>Compare regions</h1>
      <Card>
        <CommoditySearch value={sel.commodity} onSelect={(c) => { setDrill(null); update({ commodity: c.commodity_id }); }} />
        <DateRangeFilter sel={sel} update={update} showGrain={false} />
      </Card>
      {!sel.commodity && <Empty>Choose a commodity to compare states and districts.</Empty>}
      {q.isLoading && <Loading />}<ErrorBox error={q.error} />
      {q.data && (
        <div className="layout-main">
          <div className="col-main">
            <Card title={drill ? `Districts of ${drill.region}` : "States"} actions={drill && <button className="btn btn-ghost" onClick={() => setDrill(null)}>← All states</button>}>
              <p className="muted small">{String(q.data.meta.aggregation_method ?? "")}</p>
              {q.data.data.length === 0 ? <p className="muted">No reports in this period.</p> : <EChart option={bar} height={Math.max(220, q.data.data.length * 32)} label="Average reported price by region" />}
              <div className="table-wrap"><table>
                <thead><tr><th>{drill ? "District" : "State"}</th><th>Mean</th><th>Median</th><th>25th–75th pct.</th><th>Markets</th><th>Market-days reported</th><th></th></tr></thead>
                <tbody>{q.data.data.map((r) => (
                  <tr key={r.region_id}><td>{r.region}</td><td>{fmtPrice(r.mean_of_market_means)}</td><td>{fmtPrice(r.median)}</td>
                    <td>{fmtPrice(r.p25)} – {fmtPrice(r.p75)}</td><td>{r.market_count}</td><td>{r.market_reporting_days}</td>
                    <td>{!drill && <button className="link" onClick={() => setDrill(r)}>Districts →</button>}</td></tr>))}
                </tbody></table></div>
              <p className="muted small">Regions with few reporting markets are less representative — check the “Markets” column.</p>
            </Card>
            {!drill && trend.data && <Card title="Monthly trend (top 5 states by average)"><EChart option={line} label="Monthly average by state" /></Card>}
          </div>
          <SourcePanel meta={q.data.meta} />
        </div>
      )}
    </div>
  );
}
