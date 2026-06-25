import { useQuery } from "@tanstack/react-query";
import { useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Card, FreshnessBadge, useDatasetMeta } from "../components/common";
import { CommoditySearch } from "../filters/Filters";
import { api, fmtDate, type Commodity, type Envelope } from "../services/api";
import { track, useExperiment } from "../services/experiments";

// Pre-registered experiment (created by an admin): does showing popular commodities ABOVE the
// search box help people find a commodity faster? Inactive unless an admin starts it.
const EXPERIMENT = "home_popular_first";

export function Home() {
  const nav = useNavigate();
  const meta = useDatasetMeta();
  const exp = useExperiment(EXPERIMENT);
  const loadedAt = useRef(performance.now());
  const found = (id: number) => {
    if (exp.running) track(EXPERIMENT, "commodity_found", Math.round(performance.now() - loadedAt.current));
    nav(`/explore?commodity=${id}`);
  };
  const popular = useQuery({
    queryKey: ["commodities"],
    queryFn: () => api.get<Envelope<Commodity[]>>("/commodities"),
    select: (r) => [...r.data].sort((a, b) => (b.market_count ?? 0) - (a.market_count ?? 0)).slice(0, 12),
  });
  return (
    <div className={`home${exp.variant === "treatment" ? " popular-first" : ""}`}>
      <section className="hero">
        <h1>Mandi prices, from the official record</h1>
        <p className="lead">Search government-reported wholesale prices of agricultural commodities across Indian markets.
          Compare markets, follow trends and download the data — with the source and reporting date on everything.</p>
        <div className="hero-search">
          <CommoditySearch autoFocus onSelect={(c) => found(c.commodity_id)} />
        </div>
        <FreshnessBadge meta={meta.data} />
      </section>
      <div className="grid-2">
        <Card title="Most widely reported">
          {popular.data?.length === 0 && <p className="muted">No data has been loaded yet. An administrator runs the first ingestion from the official source.</p>}
          <ul className="tile-list">
            {popular.data?.map((c) => (
              <li key={c.commodity_id}><Link to={`/explore?commodity=${c.commodity_id}`} onClick={(e) => { e.preventDefault(); found(c.commodity_id); }}>
                <strong>{c.name}</strong><span className="muted small">{c.market_count} markets · last {fmtDate(c.last_reported_date)}</span>
              </Link></li>))}
          </ul>
        </Card>
        <Card title="What you can do here">
          <ul className="howto">
            <li><Link to="/explore">Explore</Link> one commodity: filter by state, district and market, see the price history.</li>
            <li><Link to="/compare">Compare</Link> up to five markets side by side.</li>
            <li><Link to="/regions">Regions</Link>: how average reported prices differ between states and districts.</li>
            <li><Link to="/analysis">Analyse</Link>: hypothesis tests, exploratory regression and a sourcing calculator.</li>
            <li><Link to="/data">Data &amp; sources</Link>: licence, coverage, quality reports and the data dictionary.</li>
          </ul>
          <p className="notice">These are prices reported by markets for a given date — not live quotes. Days without a report are shown as gaps, never as zero.</p>
        </Card>
      </div>
    </div>
  );
}
