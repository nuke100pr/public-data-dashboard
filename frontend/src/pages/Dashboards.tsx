import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Card, Empty, ErrorBox, Loading } from "../components/common";
import { useUser } from "../dashboards/SaveDashboard";
import { selectionToQuery, type Grain, type Selection } from "../filters/useSelection";
import { api, fmtDate } from "../services/api";

interface Filter { filter_type: string; commodity_id?: number; state_id?: number; district_id?: number; market_id?: number;
  date_from?: string; date_to?: string; value_text?: string }
interface Dashboard { dashboard_id: number; name: string; description: string | null; layout: { page?: string };
  is_favourite: boolean; updated_at: string; filters: Filter[] }

function toSelection(filters: Filter[]): Partial<Selection> {
  const s: Partial<Selection> = { markets: [] };
  for (const f of filters) {
    if (f.filter_type === "commodity") s.commodity = f.commodity_id;
    if (f.filter_type === "state") s.state = f.state_id;
    if (f.filter_type === "district") s.district = f.district_id;
    if (f.filter_type === "market" && f.market_id) s.markets!.push(f.market_id);
    if (f.filter_type === "date_range") { s.from = f.date_from; s.to = f.date_to; }
    if (f.filter_type === "grain") s.grain = f.value_text as Grain;
  }
  return s;
}

export function Dashboards() {
  const user = useUser();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["dashboards"], enabled: !!user, queryFn: () => api.get<{ data: Dashboard[] }>("/dashboards") });
  const del = useMutation({ mutationFn: (id: number) => api.del(`/dashboards/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["dashboards"] }) });
  const fav = useMutation({
    mutationFn: (d: Dashboard) => api.put(`/dashboards/${d.dashboard_id}`, { name: d.name, description: d.description, layout: d.layout,
      is_favourite: !d.is_favourite, filters: d.filters.map((f) => Object.fromEntries(Object.entries(f).filter(([, v]) => v !== null))) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["dashboards"] }),
  });
  if (!user) return <div className="page"><Empty><Link to="/login?next=/dashboards">Sign in</Link> to see and save dashboards.</Empty></div>;
  return (
    <div className="page">
      <h1>My dashboards</h1>
      {q.isLoading && <Loading />}<ErrorBox error={q.error ?? del.error} />
      {q.data?.data.length === 0 && <Empty>No saved dashboards yet. Use “Save as dashboard” on the Explore or Compare pages.</Empty>}
      <div className="grid-3">
        {q.data?.data.map((d) => (
          <Card key={d.dashboard_id} title={<>{d.is_favourite ? "★ " : ""}{d.name}</>}>
            <p className="muted small">Updated {fmtDate(d.updated_at)} · {d.filters.filter((f) => f.filter_type === "market").length} markets</p>
            <div className="toolbar">
              <Link className="btn" to={`${d.layout.page ?? "/explore"}?${selectionToQuery(toSelection(d.filters))}`}>Open</Link>
              <button className="btn btn-ghost" onClick={() => fav.mutate(d)}>{d.is_favourite ? "Unfavourite" : "Favourite"}</button>
              <button className="btn btn-ghost danger" onClick={() => { if (confirm(`Delete “${d.name}”?`)) del.mutate(d.dashboard_id); }}>Delete</button>
            </div>
          </Card>))}
      </div>
    </div>
  );
}
