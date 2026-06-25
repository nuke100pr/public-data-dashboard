import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { PriceHistoryChart } from "../charts/PriceHistoryChart";
import { Card, Empty, ErrorBox, Loading, NotReported, SourcePanel } from "../components/common";
import { DownloadButton } from "../components/DownloadButton";
import { StatsPanel } from "../components/StatsPanel";
import { SaveDashboardButton } from "../dashboards/SaveDashboard";
import { CommoditySearch, DateRangeFilter, LocationFilters } from "../filters/Filters";
import { selectionToQuery, useSelection } from "../filters/useSelection";
import { api, fmtDate, fmtPrice, type Envelope, type LatestRow, type Series } from "../services/api";

export function Explore() {
  const [sel, update] = useSelection();
  const latest = useQuery({
    queryKey: ["latest", sel.commodity, sel.state, sel.district], enabled: !!sel.commodity,
    queryFn: () => api.get<Envelope<LatestRow[]>>("/prices/latest", { commodity_id: sel.commodity, state_id: sel.state, district_id: sel.district, limit: 50 }),
  });
  const history = useQuery({
    queryKey: ["history", sel.commodity, sel.markets.join(","), sel.from, sel.to, sel.grain],
    enabled: !!sel.commodity && sel.markets.length > 0,
    queryFn: () => api.get<Envelope<Series[]>>("/prices/history", { commodity_id: sel.commodity, market_ids: sel.markets, from: sel.from, to: sel.to, grain: sel.grain }),
  });
  return (
    <div className="page">
      <h1>Explore prices</h1>
      <Card>
        <CommoditySearch value={sel.commodity} onSelect={(c) => update({ commodity: c.commodity_id, markets: [], state: undefined, district: undefined })} />
        <LocationFilters sel={sel} update={update} />
        <DateRangeFilter sel={sel} update={update} />
        {sel.commodity && <div className="toolbar"><SaveDashboardButton sel={sel} />
          {sel.markets.length >= 2 && <Link className="btn btn-ghost" to={`/compare?${selectionToQuery(sel)}`}>Compare these markets →</Link>}</div>}
      </Card>

      {!sel.commodity && <Empty>Search for a commodity to begin.</Empty>}
      {sel.commodity && (
        <div className="layout-main">
          <div className="col-main">
            <Card title="Price history">
              {sel.markets.length === 0 && <p className="muted">Select one or more markets above (or click a market in the table below) to draw the history.</p>}
              {history.isLoading && <Loading />}<ErrorBox error={history.error} />
              {history.data && <>
                <PriceHistoryChart series={history.data.data} grain={sel.grain} />
                <details><summary>Show as table</summary>
                  <div className="table-wrap"><table>
                    <thead><tr><th>Market</th><th>Period</th><th>Min</th><th>Modal</th><th>Max</th><th>Days reported</th></tr></thead>
                    <tbody>{history.data.data.flatMap((s) => s.points.map((p) => (
                      <tr key={`${s.market_id}-${p.period}`}><td>{s.market}</td><td>{fmtDate(p.period)}</td>
                        <td>{p.min_price == null ? <NotReported /> : fmtPrice(p.min_price)}</td>
                        <td>{p.modal_price == null ? <NotReported /> : fmtPrice(p.modal_price)}</td>
                        <td>{p.max_price == null ? <NotReported /> : fmtPrice(p.max_price)}</td><td>{p.reporting_days}</td></tr>)))}
                    </tbody></table></div>
                </details>
              </>}
            </Card>
            {sel.markets.length === 1 ? <StatsPanel sel={sel} marketId={sel.markets[0]} title="Statistics for the selected market" />
              : <StatsPanel sel={sel} title={`Statistics — ${sel.district ? "district" : sel.state ? "state" : "all markets"} (daily average across markets)`} />}
            <Card title="Latest reported price per market"
                  actions={<span className="muted small">Each row shows its own reporting date</span>}>
              {latest.isLoading && <Loading />}<ErrorBox error={latest.error} />
              <div className="table-wrap"><table>
                <thead><tr><th>Market</th><th>District</th><th>State</th><th>Reported on</th><th>Min</th><th>Modal</th><th>Max</th><th></th></tr></thead>
                <tbody>{latest.data?.data.map((r) => (
                  <tr key={r.market_id}><td>{r.market}</td><td>{r.district}</td><td>{r.state}</td><td>{fmtDate(r.last_reported_date)}</td>
                    <td>{fmtPrice(r.min_price)}</td><td>{r.modal_price == null ? <NotReported /> : fmtPrice(r.modal_price)}</td><td>{fmtPrice(r.max_price)}</td>
                    <td>{!sel.markets.includes(r.market_id) && sel.markets.length < 5 &&
                      <button className="link" onClick={() => update({ markets: [...sel.markets, r.market_id] })}>+ chart</button>}</td></tr>))}
                </tbody></table></div>
            </Card>
            <Card title="Download"><DownloadButton sel={sel} /></Card>
          </div>
          <SourcePanel meta={history.data?.meta ?? latest.data?.meta} />
        </div>
      )}
    </div>
  );
}
