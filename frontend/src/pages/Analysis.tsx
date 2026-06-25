import { useMemo, useState } from "react";
import { EChart, rupeeAxis } from "../charts/EChart";
import { Card, ErrorBox, SourcePanel } from "../components/common";
import { CommoditySearch, DateRangeFilter, LocationFilters } from "../filters/Filters";
import { useSelection } from "../filters/useSelection";
import { api, fmtPrice, type Envelope, type Meta } from "../services/api";

type Tab = "test" | "regression" | "optimise";

export function Analysis() {
  const [sel, update] = useSelection();
  const [tab, setTab] = useState<Tab>("test");
  const [meta, setMeta] = useState<Meta>();
  return (
    <div className="page">
      <h1>Analysis tools</h1>
      <p className="muted">Optional statistical tools on the reported data. Each result explains its assumptions and limits.</p>
      <Card>
        <CommoditySearch value={sel.commodity} onSelect={(c) => update({ commodity: c.commodity_id, markets: [] })} />
        <LocationFilters sel={sel} update={update} />
        <DateRangeFilter sel={sel} update={update} showGrain={false} />
      </Card>
      <div className="tabs" role="tablist">
        {([["test", "Compare two markets (hypothesis test)"], ["regression", "Explore drivers (regression)"], ["optimise", "Sourcing calculator"]] as [Tab, string][])
          .map(([t, l]) => <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{l}</button>)}
      </div>
      <div className="layout-main">
        <div className="col-main">
          {tab === "test" && <HypothesisTool commodity={sel.commodity} markets={sel.markets} from={sel.from} to={sel.to} onMeta={setMeta} />}
          {tab === "regression" && <RegressionTool commodity={sel.commodity} markets={sel.markets} from={sel.from} to={sel.to} onMeta={setMeta} />}
          {tab === "optimise" && <OptimiseTool commodity={sel.commodity} markets={sel.markets} onMeta={setMeta} />}
        </div>
        <SourcePanel meta={meta} />
      </div>
    </div>
  );
}

interface ToolProps { commodity?: number; markets: number[]; from?: string; to?: string; onMeta: (m: Meta) => void }

function useRun<T>() {
  const [state, setState] = useState<{ busy: boolean; data?: T; error?: unknown }>({ busy: false });
  const run = async (fn: () => Promise<Envelope<T>>, onMeta: (m: Meta) => void) => {
    setState({ busy: true });
    try { const r = await fn(); onMeta(r.meta); setState({ busy: false, data: r.data }); }
    catch (error) { setState({ busy: false, error }); }
  };
  return [state, run] as const;
}

interface TestResult { ok: boolean; reason?: string; n_a: number; n_b: number; mean_a: number; mean_b: number;
  difference_in_means: number; welch_t: { t: number; df: number; p_value: number; ci_95: [number, number] };
  hedges_g: number | null; mann_whitney: { p_value: number }; block_bootstrap_ci_95: [number, number];
  assumptions: { lag1_autocorrelation: (number | null)[] }; interpretation: string[] }

function HypothesisTool({ commodity, markets, from, to, onMeta }: ToolProps) {
  const [s, run] = useRun<TestResult>();
  const ready = commodity && markets.length >= 2;
  const go = () => run(() => api.post("/analytics/statistics", { commodity_id: commodity, analysis: "two_sample",
    groups: markets.slice(0, 2).map((m, i) => ({ label: `Market ${i + 1}`, market_id: m, date_from: from, date_to: to })) }), onMeta);
  const r = s.data;
  return (
    <Card title="Is the difference between two markets more than noise?">
      <p className="muted">Uses the first two selected markets. Tests whether their average daily modal prices differ (Welch's t-test), with a distribution-free check (Mann–Whitney) and a weekly block-bootstrap interval that allows for day-to-day dependence.</p>
      <button className="btn" disabled={!ready || s.busy} onClick={go}>{s.busy ? "Running…" : "Run test"}</button>
      {!ready && <span className="muted small"> Select a commodity and at least two markets.</span>}
      <ErrorBox error={s.error} />
      {r && !r.ok && <p className="error">{r.reason}</p>}
      {r?.ok && (<>
        <ul className="explain">{r.interpretation.map((l) => <li key={l}>{l}</li>)}</ul>
        <div className="table-wrap"><table><tbody>
          <tr><th>Reported days</th><td>{r.n_a} vs {r.n_b}</td></tr>
          <tr><th>Difference in means</th><td>{fmtPrice(r.difference_in_means)}</td></tr>
          <tr><th>95% CI (Welch)</th><td>{fmtPrice(r.welch_t.ci_95[0])} to {fmtPrice(r.welch_t.ci_95[1])}</td></tr>
          <tr><th>95% CI (block bootstrap)</th><td>{fmtPrice(r.block_bootstrap_ci_95[0])} to {fmtPrice(r.block_bootstrap_ci_95[1])}</td></tr>
          <tr><th>Welch t / df / p</th><td>{r.welch_t.t} / {r.welch_t.df} / {r.welch_t.p_value.toExponential(2)}</td></tr>
          <tr><th>Mann–Whitney p</th><td>{r.mann_whitney.p_value.toExponential(2)}</td></tr>
          <tr><th>Effect size (Hedges' g)</th><td>{r.hedges_g ?? "—"}</td></tr>
          <tr><th>Lag-1 autocorrelation</th><td>{r.assumptions.lag1_autocorrelation.map((x) => (x == null ? "—" : x.toFixed(2))).join(" / ")}</td></tr>
        </tbody></table></div>
      </>)}
    </Card>
  );
}

interface RegResult { ok: boolean; reason?: string; coefficients: { name: string; estimate: number; std_error: number; p_value: number; ci_95: [number, number] }[];
  r_squared: number; adj_r_squared: number; test_metrics: { rmse: number; mae: number; mape_pct: number };
  naive_baseline_test_metrics: { rmse: number; mae: number; mape_pct: number }; beats_naive_baseline: boolean;
  fitted: { date: string; observed: number; predicted: number; set: string }[]; residuals: { date: string; value: number }[]; notes: string[] }

const FEATURES = [["trend", "Time trend"], ["month", "Month of year"], ["lag_1", "Previous day's price"], ["lag_7", "Price a week earlier"], ["other_market", "Second market's price"]];

function RegressionTool({ commodity, markets, from, to, onMeta }: ToolProps) {
  const [features, setFeatures] = useState<string[]>(["trend", "month"]);
  const [s, run] = useRun<RegResult>();
  const needsOther = features.includes("other_market");
  const ready = commodity && markets.length >= (needsOther ? 2 : 1) && features.length > 0;
  const go = () => run(() => api.post("/analytics/regression", { commodity_id: commodity, market_id: markets[0],
    other_market_id: needsOther ? markets[1] : undefined, date_from: from, date_to: to, features }), onMeta);
  const r = s.data;
  const fitOpt = useMemo(() => r?.ok ? {
    tooltip: { trigger: "axis" }, legend: { top: 0 }, grid: { left: 70, right: 20, top: 30, bottom: 30 },
    xAxis: { type: "category", data: r.fitted.map((p) => p.date) }, yAxis: rupeeAxis,
    series: [{ name: "Observed", type: "line", showSymbol: false, data: r.fitted.map((p) => p.observed) },
             { name: "Model (train)", type: "line", showSymbol: false, data: r.fitted.map((p) => (p.set === "train" ? p.predicted : null)) },
             { name: "Model (test)", type: "line", showSymbol: false, lineStyle: { type: "dashed" }, data: r.fitted.map((p) => (p.set === "test" ? p.predicted : null)) }],
  } : {}, [r]);
  const resOpt = useMemo(() => r?.ok ? {
    tooltip: { trigger: "axis" }, grid: { left: 70, right: 20, top: 20, bottom: 30 },
    xAxis: { type: "category", data: r.residuals.map((p) => p.date) }, yAxis: { type: "value", name: "₹" },
    series: [{ name: "Residual", type: "bar", data: r.residuals.map((p) => p.value) }],
  } : {}, [r]);
  return (
    <Card title="Exploratory regression on the first selected market">
      <p className="notice">Exploratory only — a simple model is not a reliable price forecast.</p>
      <fieldset className="checks"><legend>Explanatory variables</legend>
        {FEATURES.map(([k, l]) => <label key={k}><input type="checkbox" checked={features.includes(k)}
          onChange={(e) => setFeatures(e.target.checked ? [...features, k] : features.filter((f) => f !== k))} /> {l}</label>)}
      </fieldset>
      <button className="btn" disabled={!ready || s.busy} onClick={go}>{s.busy ? "Fitting…" : "Fit model"}</button>
      {!ready && <span className="muted small"> Select a commodity and market{needsOther ? "s (two needed)" : ""}.</span>}
      <ErrorBox error={s.error} />
      {r && !r.ok && <p className="error">{r.reason}</p>}
      {r?.ok && (<>
        <ul className="explain">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        <div className="stat-grid">
          <div className="stat"><span className="stat-label">R² (train)</span><span className="stat-value">{r.r_squared}</span></div>
          <div className="stat"><span className="stat-label">Test RMSE</span><span className="stat-value">{fmtPrice(r.test_metrics.rmse)}</span></div>
          <div className="stat"><span className="stat-label">Naive RMSE</span><span className="stat-value">{fmtPrice(r.naive_baseline_test_metrics.rmse)}</span></div>
          <div className="stat"><span className="stat-label">Test MAPE</span><span className="stat-value">{r.test_metrics.mape_pct}%</span></div>
        </div>
        <EChart option={fitOpt} height={300} label="Observed versus model values" />
        <h3>Residuals</h3><EChart option={resOpt} height={200} label="Residuals over time" />
        <div className="table-wrap"><table>
          <thead><tr><th>Term</th><th>Estimate</th><th>Std. error</th><th>95% CI</th><th>p</th></tr></thead>
          <tbody>{r.coefficients.map((c) => <tr key={c.name}><td>{c.name}</td><td>{c.estimate}</td><td>{c.std_error}</td>
            <td>{c.ci_95[0]} to {c.ci_95[1]}</td><td>{c.p_value.toExponential(2)}</td></tr>)}</tbody></table></div>
      </>)}
    </Card>
  );
}

interface OptResult { status: string; reason?: string; total_cost?: number; average_cost_per_quintal?: number; label: string;
  allocation?: { market_id: number; name: string; price: number; price_date: string; transport_cost: number; unit_cost: number; quantity: number; cost: number }[];
  binding_constraints?: string[]; assumptions: string[]; skipped_no_price: string[] }

function OptimiseTool({ commodity, markets, onMeta }: ToolProps) {
  const [qty, setQty] = useState(100);
  const [budget, setBudget] = useState<string>("");
  const [basis, setBasis] = useState<"latest_modal" | "avg_modal_30d">("latest_modal");
  const [inputs, setInputs] = useState<Record<number, { transport: number; available: string }>>({});
  const [s, run] = useRun<OptResult>();
  const ready = commodity && markets.length >= 1 && qty > 0;
  const go = () => run(() => api.post("/analytics/optimisation", {
    commodity_id: commodity, required_quantity_quintals: qty, budget: budget ? Number(budget) : undefined, price_basis: basis,
    markets: markets.map((m) => ({ market_id: m, transport_cost_per_quintal: inputs[m]?.transport ?? 0,
      available_quantity: inputs[m]?.available ? Number(inputs[m].available) : undefined })) }), onMeta);
  const r = s.data;
  return (
    <Card title="Hypothetical sourcing calculator">
      <p className="notice">Calculates the lowest-cost split of a purchase across the selected markets <em>under your assumptions</em>. Not a trading recommendation.</p>
      <div className="filters">
        <div className="field"><label htmlFor="o-q">Quantity needed (quintals)</label><input id="o-q" type="number" min={1} value={qty} onChange={(e) => setQty(Number(e.target.value))} /></div>
        <div className="field"><label htmlFor="o-b">Budget (₹, optional)</label><input id="o-b" type="number" min={0} value={budget} onChange={(e) => setBudget(e.target.value)} /></div>
        <div className="field"><label htmlFor="o-p">Price basis</label>
          <select id="o-p" value={basis} onChange={(e) => setBasis(e.target.value as typeof basis)}>
            <option value="latest_modal">Latest reported modal price</option><option value="avg_modal_30d">Average of last 30 days</option></select></div>
      </div>
      {markets.length === 0 ? <p className="muted">Select markets above.</p> : (
        <div className="table-wrap"><table><thead><tr><th>Market id</th><th>Your transport cost (₹/quintal)</th><th>Available quantity (optional)</th></tr></thead>
          <tbody>{markets.map((m) => <tr key={m}><td>{m}</td>
            <td><input type="number" min={0} aria-label={`Transport cost for market ${m}`} value={inputs[m]?.transport ?? 0}
                       onChange={(e) => setInputs({ ...inputs, [m]: { transport: Number(e.target.value), available: inputs[m]?.available ?? "" } })} /></td>
            <td><input type="number" min={0} aria-label={`Available quantity at market ${m}`} value={inputs[m]?.available ?? ""}
                       onChange={(e) => setInputs({ ...inputs, [m]: { transport: inputs[m]?.transport ?? 0, available: e.target.value } })} /></td></tr>)}</tbody></table></div>)}
      <button className="btn" disabled={!ready || s.busy} onClick={go}>{s.busy ? "Calculating…" : "Calculate"}</button>
      <ErrorBox error={s.error} />
      {r && (<>
        <p className="badge badge-warn">{r.label}</p>
        {r.status !== "optimal" ? <p className="error">{r.reason}</p> : (<>
          <p>Total {fmtPrice(r.total_cost)} · average {fmtPrice(r.average_cost_per_quintal)} per quintal
            {r.binding_constraints?.length ? ` · limits reached: ${r.binding_constraints.join(", ")}` : ""}</p>
          <div className="table-wrap"><table><thead><tr><th>Market</th><th>Price used</th><th>Price date</th><th>Transport</th><th>Landed cost</th><th>Quantity</th><th>Cost</th></tr></thead>
            <tbody>{r.allocation?.map((a) => <tr key={a.market_id}><td>{a.name}</td><td>{fmtPrice(a.price)}</td><td>{a.price_date}</td>
              <td>{fmtPrice(a.transport_cost)}</td><td>{fmtPrice(a.unit_cost)}</td><td>{a.quantity}</td><td>{fmtPrice(a.cost)}</td></tr>)}</tbody></table></div>
        </>)}
        {r.skipped_no_price.length > 0 && <p className="muted">Skipped (no reported price): {r.skipped_no_price.join(", ")}</p>}
        <h3>Assumptions</h3><ul className="explain">{r.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
      </>)}
    </Card>
  );
}
