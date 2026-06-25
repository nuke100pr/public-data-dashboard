import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { api, fmtDate, type Commodity, type District, type Envelope, type Market, type State } from "../services/api";
import type { Grain, Selection } from "./useSelection";

function useDebounced<T>(value: T, ms = 200): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

export function CommoditySearch({ value, onSelect, autoFocus }: { value?: number; onSelect: (c: Commodity) => void; autoFocus?: boolean }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const dq = useDebounced(q.trim());
  const listId = useId();
  const current = useQuery({
    queryKey: ["commodity", value], enabled: !!value,
    queryFn: () => api.get<Envelope<Commodity>>(`/commodities/${value}`),
  });
  const results = useQuery({
    queryKey: ["commodity-search", dq], enabled: dq.length >= 1,
    queryFn: () => api.get<Envelope<Commodity[]>>("/commodities/search", { q: dq, limit: 8 }),
  });
  const hits = results.data?.data ?? [];
  const choose = (c: Commodity) => { onSelect(c); setQ(""); setOpen(false); };
  return (
    <div className="combo">
      <label htmlFor={`${listId}-input`}>Commodity</label>
      <input id={`${listId}-input`} type="search" role="combobox" aria-expanded={open && hits.length > 0}
             aria-controls={listId} aria-autocomplete="list" autoFocus={autoFocus} autoComplete="off"
             placeholder={current.data?.data.name ?? "Search: tomato, wheat, onion…"} value={q}
             onChange={(e) => { setQ(e.target.value); setOpen(true); setActive(0); }}
             onKeyDown={(e) => {
               if (e.key === "ArrowDown") setActive((a) => Math.min(a + 1, hits.length - 1));
               else if (e.key === "ArrowUp") setActive((a) => Math.max(a - 1, 0));
               else if (e.key === "Enter" && hits[active]) { e.preventDefault(); choose(hits[active]); }
               else if (e.key === "Escape") setOpen(false);
             }}
             onBlur={() => setTimeout(() => setOpen(false), 150)} />
      {open && dq && (
        <ul id={listId} role="listbox" className="combo-list">
          {results.isLoading && <li className="muted">Searching…</li>}
          {!results.isLoading && hits.length === 0 && <li className="muted">No commodity matches “{dq}”.</li>}
          {hits.map((c, i) => (
            <li key={c.commodity_id} role="option" aria-selected={i === active} className={i === active ? "active" : ""}
                onMouseDown={() => choose(c)}>
              <strong>{c.name}</strong>
              {c.matched_alias && c.matched_alias !== c.name.toUpperCase() && <span className="muted"> · also “{c.matched_alias.toLowerCase()}”</span>}
              <span className="muted right">{c.market_count ?? 0} markets · last {fmtDate(c.last_reported_date)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function LocationFilters({ sel, update, multi = true }: {
  sel: Selection; update: (p: Partial<Selection>) => void; multi?: boolean;
}) {
  const states = useQuery({
    queryKey: ["states", sel.commodity], enabled: !!sel.commodity,
    queryFn: () => api.get<Envelope<State[]>>("/states", { commodity_id: sel.commodity }),
  });
  const districts = useQuery({
    queryKey: ["districts", sel.state, sel.commodity], enabled: !!sel.state && !!sel.commodity,
    queryFn: () => api.get<Envelope<District[]>>("/districts", { state_id: sel.state, commodity_id: sel.commodity }),
  });
  const markets = useQuery({
    queryKey: ["markets", sel.state, sel.district, sel.commodity], enabled: !!sel.commodity && !!sel.state,
    queryFn: () => api.get<Envelope<Market[]>>("/markets", { state_id: sel.state, district_id: sel.district, commodity_id: sel.commodity }),
  });
  const selected = useQuery({
    queryKey: ["markets-selected", sel.markets.join(",")], enabled: sel.markets.length > 0,
    queryFn: () => Promise.all(sel.markets.map((id) => api.get<Envelope<Market>>(`/markets/${id}`))),
  });
  const toggle = (id: number) => {
    if (sel.markets.includes(id)) update({ markets: sel.markets.filter((m) => m !== id) });
    else if (!multi) update({ markets: [id] });
    else if (sel.markets.length < 5) update({ markets: [...sel.markets, id] });
  };
  if (!sel.commodity) return <p className="muted">Choose a commodity first.</p>;
  return (
    <div className="filters">
      <div className="field">
        <label htmlFor="f-state">State</label>
        <select id="f-state" value={sel.state ?? ""} onChange={(e) => update({ state: e.target.value ? Number(e.target.value) : undefined, district: undefined })}>
          <option value="">All states</option>
          {states.data?.data.map((s) => <option key={s.state_id} value={s.state_id}>{s.name} ({s.markets_reporting})</option>)}
        </select>
      </div>
      <div className="field">
        <label htmlFor="f-district">District</label>
        <select id="f-district" disabled={!sel.state} value={sel.district ?? ""} onChange={(e) => update({ district: e.target.value ? Number(e.target.value) : undefined })}>
          <option value="">All districts</option>
          {districts.data?.data.map((d) => <option key={d.district_id} value={d.district_id}>{d.name} ({d.markets_reporting})</option>)}
        </select>
      </div>
      <div className="field grow">
        <span className="label">Markets {multi ? "(up to 5)" : ""}</span>
        <div className="chips">
          {selected.data?.map(({ data: m }) => (
            <button key={m.market_id} className="chip chip-on" onClick={() => toggle(m.market_id)} aria-label={`Remove ${m.name}`}>
              {m.name} <span aria-hidden>×</span>
            </button>
          ))}
          {sel.markets.length === 0 && <span className="muted">None selected</span>}
        </div>
        {sel.state ? (
          <div className="market-list" role="group" aria-label="Markets reporting this commodity">
            {markets.data?.data.filter((m) => !sel.markets.includes(m.market_id)).map((m) => (
              <button key={m.market_id} className="chip" disabled={multi && sel.markets.length >= 5} onClick={() => toggle(m.market_id)}
                      title={`Last reported ${fmtDate(m.last_reported_date)}`}>
                + {m.name} <span className="muted">· {m.district}</span>
              </button>
            ))}
            {markets.data?.data.length === 0 && <span className="muted">No market in this area reported this commodity.</span>}
          </div>
        ) : <p className="muted small">Pick a state to list its markets.</p>}
      </div>
    </div>
  );
}

const PRESETS: [string, number][] = [["30 days", 30], ["90 days", 90], ["6 months", 182], ["1 year", 365], ["3 years", 1095]];

export function DateRangeFilter({ sel, update, showGrain = true }: { sel: Selection; update: (p: Partial<Selection>) => void; showGrain?: boolean }) {
  const setPreset = (days: number) => {
    const to = new Date();
    const from = new Date(to);
    from.setDate(from.getDate() - days);
    update({ from: from.toISOString().slice(0, 10), to: to.toISOString().slice(0, 10) });
  };
  return (
    <div className="filters">
      <div className="field"><label htmlFor="f-from">From</label>
        <input id="f-from" type="date" value={sel.from} max={sel.to} onChange={(e) => update({ from: e.target.value })} /></div>
      <div className="field"><label htmlFor="f-to">To</label>
        <input id="f-to" type="date" value={sel.to} min={sel.from} onChange={(e) => update({ to: e.target.value })} /></div>
      <div className="field"><span className="label">Quick range</span>
        <div className="seg">{PRESETS.map(([l, d]) => <button key={l} onClick={() => setPreset(d)}>{l}</button>)}</div></div>
      {showGrain && (
        <div className="field"><span className="label">Show</span>
          <div className="seg" role="radiogroup">
            {(["day", "week", "month"] as Grain[]).map((g) => (
              <button key={g} role="radio" aria-checked={sel.grain === g} className={sel.grain === g ? "on" : ""} onClick={() => update({ grain: g })}>
                {g === "day" ? "Daily" : g === "week" ? "Weekly" : "Monthly"}
              </button>))}
          </div></div>)}
    </div>
  );
}
