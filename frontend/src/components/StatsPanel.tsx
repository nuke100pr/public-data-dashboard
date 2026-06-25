import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { EChart, rupeeAxis } from "../charts/EChart";
import type { Selection } from "../filters/useSelection";
import { api, fmtPrice, type Envelope, type Stats } from "../services/api";
import { Card, ErrorBox, Loading } from "./common";

export function StatsPanel({ sel, marketId, title }: { sel: Selection; marketId?: number; title: string }) {
  const q = useQuery({
    queryKey: ["stats", sel.commodity, marketId, sel.state, sel.district, sel.from, sel.to],
    enabled: !!sel.commodity,
    queryFn: () => api.get<Envelope<Stats>>("/prices/statistics", {
      commodity_id: sel.commodity, market_id: marketId, state_id: marketId ? undefined : sel.state,
      district_id: marketId ? undefined : sel.district, from: sel.from, to: sel.to }),
  });
  const s = q.data?.data;
  const option = useMemo(() => s?.moving_average_7d ? {
    tooltip: { trigger: "axis" }, legend: { top: 0 }, grid: { left: 70, right: 20, top: 30, bottom: 30 },
    xAxis: { type: "category", data: s.moving_average_7d.map((p) => p.date) }, yAxis: rupeeAxis,
    series: [
      { name: "7-day average", type: "line", showSymbol: false, data: s.moving_average_7d.map((p) => p.value) },
      { name: "30-day average", type: "line", showSymbol: false, data: s.moving_average_30d?.map((p) => p.value) },
    ],
  } : {}, [s]);
  return (
    <Card title={title}>
      {q.isLoading && <Loading />}<ErrorBox error={q.error} />
      {s && s.n === 0 && <p className="muted">No reported prices in this period.</p>}
      {s && s.n > 0 && (<>
        <div className="stat-grid">
          <Stat label="Average" value={fmtPrice(s.mean)} />
          <Stat label="Median" value={fmtPrice(s.median)} />
          <Stat label="Lowest" value={fmtPrice(s.min)} />
          <Stat label="Highest" value={fmtPrice(s.max)} />
          <Stat label="Std. deviation" value={fmtPrice(s.std)} />
          <Stat label="Variability (CV)" value={s.cv != null ? `${(s.cv * 100).toFixed(0)}%` : "—"} />
          <Stat label="First → last week" value={s.pct_change_first_to_last_week != null ? `${s.pct_change_first_to_last_week > 0 ? "+" : ""}${s.pct_change_first_to_last_week}%` : "—"} />
          <Stat label="Reported days" value={String(s.n)} />
        </div>
        <ul className="explain">{(Array.isArray(s.explanation) ? s.explanation : [s.explanation]).map((l) => <li key={l}>{l}</li>)}</ul>
        {s.moving_average_7d && s.moving_average_7d.length > 1 && <EChart option={option} height={240} label="Moving averages" />}
      </>)}
    </Card>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return <div className="stat"><span className="stat-label">{label}</span><span className="stat-value">{value}</span></div>;
}
