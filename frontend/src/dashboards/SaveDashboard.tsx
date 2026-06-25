import { useState, useSyncExternalStore } from "react";
import { Link, useLocation } from "react-router-dom";
import type { Selection } from "../filters/useSelection";
import { api, ApiError, auth } from "../services/api";

export function useUser() {
  return useSyncExternalStore((cb) => auth.subscribe(cb), () => auth.user);
}

export function selectionToFilters(sel: Selection) {
  const f: Record<string, unknown>[] = [];
  if (sel.commodity) f.push({ filter_type: "commodity", commodity_id: sel.commodity });
  if (sel.state) f.push({ filter_type: "state", state_id: sel.state });
  if (sel.district) f.push({ filter_type: "district", district_id: sel.district });
  sel.markets.forEach((m) => f.push({ filter_type: "market", market_id: m }));
  f.push({ filter_type: "date_range", date_from: sel.from, date_to: sel.to });
  f.push({ filter_type: "grain", value_text: sel.grain });
  return f;
}

export function SaveDashboardButton({ sel }: { sel: Selection }) {
  const user = useUser();
  const loc = useLocation();
  const [name, setName] = useState("");
  const [open, setOpen] = useState(false);
  const [msg, setMsg] = useState<string>();
  if (!user) return <Link className="btn btn-ghost" to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`}>Sign in to save this view</Link>;
  const save = async () => {
    try {
      await api.post("/dashboards", { name, layout: { page: loc.pathname }, filters: selectionToFilters(sel) });
      setMsg("Saved. Find it under My dashboards."); setOpen(false); setName("");
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "Could not save"); }
  };
  return (
    <span className="save">
      {!open ? <button className="btn btn-ghost" onClick={() => setOpen(true)}>Save as dashboard</button> : (
        <form onSubmit={(e) => { e.preventDefault(); save(); }} className="inline-form">
          <input aria-label="Dashboard name" required maxLength={120} placeholder="Name, e.g. Tomato – Nashik markets" value={name} onChange={(e) => setName(e.target.value)} />
          <button className="btn" type="submit">Save</button>
          <button className="btn btn-ghost" type="button" onClick={() => setOpen(false)}>Cancel</button>
        </form>)}
      {msg && <span className="muted small"> {msg}</span>}
    </span>
  );
}
