import { useQuery } from "@tanstack/react-query";
import { PriceHistoryChart } from "../charts/PriceHistoryChart";
import { Card, Empty, ErrorBox, Loading, SourcePanel } from "../components/common";
import { SaveDashboardButton } from "../dashboards/SaveDashboard";
import { CommoditySearch, DateRangeFilter, LocationFilters } from "../filters/Filters";
import { useSelection } from "../filters/useSelection";
import { api, fmtDate, fmtPrice, type CompareRow, type Envelope, type Series } from "../services/api";

interface CompareData { summary: CompareRow[]; markets_without_reports: number[]; series: Series[] }

export function Compare() {
  const [sel, update] = useSelection();
  const q = useQuery({
    queryKey: ["compare", sel.commodity, sel.markets.join(","), sel.from, sel.to, sel.grain],
    enabled: !!sel.commodity && sel.markets.length >= 2,
    queryFn: () => api.get<Envelope<CompareData>>("/prices/compare", { commodity_id: sel.commodity, market_ids: sel.markets, from: sel.from, to: sel.to, grain: sel.grain }),
  });
  const d = q.data?.data;
  return (
    <div className="page">
      <h1>Compare markets</h1>
      <Card>
        <CommoditySearch value={sel.commodity} onSelect={(c) => update({ commodity: c.commodity_id, markets: [] })} />
        <LocationFilters sel={sel} update={update} />
        <DateRangeFilter sel={sel} update={update} />
        {sel.commodity && <div className="toolbar"><SaveDashboardButton sel={sel} /></div>}
      </Card>
      {(!sel.commodity || sel.markets.length < 2) && <Empty>Choose a commodity and at least two markets (you can pick markets from different states).</Empty>}
      {q.isLoading && <Loading />}<ErrorBox error={q.error} />
      {d && (
        <div className="layout-main">
          <div className="col-main">
            <p className="notice">{String(q.data?.meta.note ?? "")}</p>
            <Card title="Side by side">
              <div className="table-wrap"><table>
                <thead><tr><th>Market</th><th>Last reported</th><th>Last min</th><th>Last modal</th><th>Last max</th>
                  <th>Period avg modal</th><th>Difference vs first</th><th>Variability (std)</th><th>Days reported</th></tr></thead>
                <tbody>{d.summary.map((r) => (
                  <tr key={r.market_id}><td><strong>{r.market}</strong><br /><span className="muted small">{r.district}, {r.state}</span></td>
                    <td>{fmtDate(r.last_reported_date)}</td><td>{fmtPrice(r.last_min_price)}</td><td>{fmtPrice(r.last_modal_price)}</td>
                    <td>{fmtPrice(r.last_max_price)}</td><td>{fmtPrice(r.period_avg_modal)}</td>
                    <td className={r.diff_vs_first_selected && r.diff_vs_first_selected > 0 ? "pos" : r.diff_vs_first_selected && r.diff_vs_first_selected < 0 ? "neg" : ""}>
                      {r.diff_vs_first_selected == null ? "—" : `${r.diff_vs_first_selected > 0 ? "+" : ""}${fmtPrice(r.diff_vs_first_selected)}`}</td>
                    <td>{fmtPrice(r.period_std_modal)}</td><td>{r.reporting_days}</td></tr>))}
                </tbody></table></div>
              {d.markets_without_reports.length > 0 && <p className="muted">{d.markets_without_reports.length} selected market(s) reported nothing for this commodity in the period.</p>}
              <p className="muted small">Difference = period average modal price minus that of the first market you selected. Dates differ between markets: compare the “Last reported” column before comparing last prices.</p>
            </Card>
            <Card title="Over time"><PriceHistoryChart series={d.series} grain={sel.grain} /></Card>
          </div>
          <SourcePanel meta={q.data?.meta} />
        </div>
      )}
    </div>
  );
}
