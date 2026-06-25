import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Card, Empty, ErrorBox, Loading } from "../components/common";
import { useUser } from "../dashboards/SaveDashboard";
import { api } from "../services/api";

interface Run { run_id: number; job: string; trigger: string; window_start: string; window_end: string; status: string; attempt: number;
  pages_fetched: number; records_received: number; records_accepted: number | null; records_rejected: number | null;
  error_message: string | null; started_at: string | null; duration_s: number | null }

export function Admin() {
  const user = useUser();
  const [tab, setTab] = useState("runs");
  if (!user) return <div className="page"><Empty>Sign in as an administrator.</Empty></div>;
  if (user.role !== "admin") return <div className="page"><Empty>Administrator role required.</Empty></div>;
  return (
    <div className="page">
      <h1>Administration</h1>
      <div className="tabs" role="tablist">
        {[["runs", "Ingestion"], ["quality", "Data quality"], ["entities", "Name review"], ["limits", "API limits"], ["users", "Users"]].map(([k, l]) =>
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}
      </div>
      {tab === "runs" && <Runs />}{tab === "quality" && <Quality />}{tab === "entities" && <Entities />}
      {tab === "limits" && <Limits />}{tab === "users" && <Users />}
    </div>
  );
}

function Runs() {
  const qc = useQueryClient();
  const [detail, setDetail] = useState<number>();
  const today = new Date().toISOString().slice(0, 10);
  const [win, setWin] = useState({ from: today, to: today });
  const hist = useQuery({ queryKey: ["admin-runs"], queryFn: () => api.get<{ data: Run[] }>("/admin/ingestion/history", { limit: 100 }), refetchInterval: 15000 });
  const fresh = useQuery({ queryKey: ["admin-fresh"], queryFn: () => api.get<{ data: Record<string, unknown>[]; default_partition_rows: number }>("/admin/freshness") });
  const run = useMutation({ mutationFn: () => api.post("/admin/ingestion/run", { date_from: win.from, date_to: win.to }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-runs"] }) });
  const d = useQuery({ queryKey: ["admin-run", detail], enabled: !!detail, queryFn: () => api.get<{ data: Record<string, unknown> }>(`/admin/ingestion/runs/${detail}`) });
  const f = fresh.data?.data[0];
  return (<>
    <Card title="Freshness">
      {f ? <p>Last reported date <strong>{String(f.last_reported_date ?? "—")}</strong> · lag {String(f.lag_days ?? "—")} days ·
        {f.is_stale ? <span className="badge badge-warn"> stale</span> : <span className="badge badge-ok"> on time</span>} ·
        rows in default partition: {fresh.data?.default_partition_rows}</p> : <Loading />}
    </Card>
    <Card title="Run ingestion now">
      <div className="filters">
        <label className="field">From<input type="date" value={win.from} onChange={(e) => setWin({ ...win, from: e.target.value })} /></label>
        <label className="field">To<input type="date" value={win.to} onChange={(e) => setWin({ ...win, to: e.target.value })} /></label>
        <button className="btn" onClick={() => run.mutate()} disabled={run.isPending}>Queue run</button>
      </div>
      <ErrorBox error={run.error} />{run.isSuccess && <p className="muted">Queued — the worker starts it within about 30 seconds.</p>}
    </Card>
    <Card title="Run history">
      {hist.isLoading && <Loading />}<ErrorBox error={hist.error} />
      <div className="table-wrap"><table><thead><tr><th>Run</th><th>Job</th><th>Trigger</th><th>Window</th><th>Status</th><th>Pages</th><th>Received</th><th>Accepted</th><th>Rejected</th><th>Duration</th><th>Error</th></tr></thead>
        <tbody>{hist.data?.data.map((r) => <tr key={r.run_id} className={`status-${r.status}`}>
          <td><button className="link" onClick={() => setDetail(r.run_id)}>{r.run_id}</button></td><td>{r.job}</td><td>{r.trigger}{r.attempt > 1 ? ` #${r.attempt}` : ""}</td>
          <td>{r.window_start} – {r.window_end}</td><td>{r.status}</td><td>{r.pages_fetched}</td><td>{r.records_received}</td>
          <td>{r.records_accepted ?? "—"}</td><td>{r.records_rejected ?? "—"}</td><td>{r.duration_s ? `${Math.round(r.duration_s)} s` : "—"}</td>
          <td className="small">{r.error_message}</td></tr>)}</tbody></table></div>
    </Card>
    {detail && <Card title={`Run ${detail} — lineage`} actions={<button className="link" onClick={() => setDetail(undefined)}>Close</button>}>
      {d.isLoading ? <Loading /> : <pre className="json">{JSON.stringify(d.data?.data, null, 2)}</pre>}</Card>}
  </>);
}

function Quality() {
  const q = useQuery({ queryKey: ["admin-dq"], queryFn: () => api.get<{ data: Record<string, unknown>[]; totals: Record<string, number> }>("/admin/data-quality") });
  return (
    <Card title="Data-quality reports">
      {q.isLoading && <Loading />}<ErrorBox error={q.error} />
      {q.data && <p>All runs: received {q.data.totals.received ?? 0} · accepted {q.data.totals.accepted ?? 0} · rejected {q.data.totals.rejected ?? 0} · flagged {q.data.totals.flagged ?? 0}</p>}
      <div className="table-wrap"><table><thead><tr><th>Run</th><th>Window</th><th>Received</th><th>Accepted</th><th>Corrected</th><th>Flagged</th><th>Rejected</th><th>Duplicates (exact / conflict)</th><th>By rule</th></tr></thead>
        <tbody>{q.data?.data.map((r) => <tr key={String(r.report_id)}><td>{String(r.run_id)}</td><td>{String(r.window_start)} – {String(r.window_end)}</td>
          <td>{String(r.records_received)}</td><td>{String(r.records_accepted)}</td><td>{String(r.records_corrected)}</td><td>{String(r.records_flagged)}</td>
          <td>{String(r.records_rejected)}</td><td>{String(r.duplicates_exact)} / {String(r.duplicates_conflicting)}</td>
          <td className="small">{Object.entries((r.rule_counts as Record<string, number>) ?? {}).map(([k, v]) => `${k}: ${v}`).join(", ")}</td></tr>)}</tbody></table></div>
    </Card>
  );
}

interface Prov { markets: { market_id: number; name: string; district: string; state: string; rows: number }[]; commodities: { commodity_id: number; name: string; rows: number }[] }

function Entities() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin-prov"], queryFn: () => api.get<{ data: Prov }>("/admin/entities/provisional") });
  const [into, setInto] = useState<Record<string, string>>({});
  const act = useMutation({
    mutationFn: (b: { action: "confirm" | "merge"; entity: "market" | "commodity"; from_id: number; into_id?: number }) =>
      api.post(`/admin/entities/${b.action}`, { entity: b.entity, from_id: b.from_id, into_id: b.into_id }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-prov"] }),
  });
  const row = (entity: "market" | "commodity", id: number, label: string, rows: number) => (
    <tr key={`${entity}-${id}`}><td>{id}</td><td>{label}</td><td>{rows}</td>
      <td><button className="btn btn-ghost" onClick={() => act.mutate({ action: "confirm", entity, from_id: id })}>Confirm</button></td>
      <td><input aria-label={`Merge ${label} into id`} placeholder="target id" size={8} value={into[`${entity}-${id}`] ?? ""}
                 onChange={(e) => setInto({ ...into, [`${entity}-${id}`]: e.target.value })} />
        <button className="btn btn-ghost" disabled={!into[`${entity}-${id}`]}
                onClick={() => act.mutate({ action: "merge", entity, from_id: id, into_id: Number(into[`${entity}-${id}`]) })}>Merge</button></td></tr>);
  return (<>
    <p className="muted">New names seen in the source are added as provisional. Confirm them, or merge a misspelling into the correct entry (its aliases move too, so future loads map correctly).</p>
    <ErrorBox error={q.error ?? act.error} />
    <Card title="Provisional commodities"><table><thead><tr><th>Id</th><th>Name</th><th>Rows</th><th></th><th>Merge into</th></tr></thead>
      <tbody>{q.data?.data.commodities.map((c) => row("commodity", c.commodity_id, c.name, c.rows))}</tbody></table></Card>
    <Card title="Provisional markets"><div className="table-wrap"><table><thead><tr><th>Id</th><th>Market</th><th>Rows</th><th></th><th>Merge into</th></tr></thead>
      <tbody>{q.data?.data.markets.map((m) => row("market", m.market_id, `${m.name} — ${m.district}, ${m.state}`, m.rows))}</tbody></table></div></Card>
  </>);
}

function Limits() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin-limits"], queryFn: () => api.get<{ data: { name: string; requests_per_minute: number; max_export_rows: number | null }[] }>("/admin/api-limits") });
  const save = useMutation({ mutationFn: (p: { name: string; requests_per_minute: number; max_export_rows: number | null }) =>
    api.put(`/admin/api-limits/${p.name}`, p), onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-limits"] }) });
  return (
    <Card title="API limits (applied within a minute)"><ErrorBox error={save.error} />
      <table><thead><tr><th>Policy</th><th>Requests / minute</th><th>Max export rows</th><th></th></tr></thead>
        <tbody>{q.data?.data.map((p) => <LimitRow key={p.name} p={p} onSave={(v) => save.mutate(v)} />)}</tbody></table></Card>
  );
}

function LimitRow({ p, onSave }: { p: { name: string; requests_per_minute: number; max_export_rows: number | null }; onSave: (v: typeof p) => void }) {
  const [rpm, setRpm] = useState(p.requests_per_minute);
  const [rows, setRows] = useState(p.max_export_rows ?? "");
  return <tr><td>{p.name}</td><td><input type="number" min={1} value={rpm} onChange={(e) => setRpm(Number(e.target.value))} /></td>
    <td><input type="number" min={1} value={rows} placeholder="unlimited" onChange={(e) => setRows(e.target.value)} /></td>
    <td><button className="btn btn-ghost" onClick={() => onSave({ name: p.name, requests_per_minute: rpm, max_export_rows: rows === "" ? null : Number(rows) })}>Save</button></td></tr>;
}

function Users() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin-users"], queryFn: () => api.get<{ data: { user_id: number; email: string; role: string; is_active: boolean; created_at: string; last_login_at: string | null }[] }>("/admin/users") });
  const patch = useMutation({ mutationFn: (b: { id: number; role?: string; is_active?: boolean }) => api.patch(`/admin/users/${b.id}`, { role: b.role, is_active: b.is_active }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-users"] }) });
  return (
    <Card title="Users"><ErrorBox error={patch.error} />
      <div className="table-wrap"><table><thead><tr><th>Id</th><th>E-mail</th><th>Role</th><th>Active</th><th>Last sign-in</th><th></th></tr></thead>
        <tbody>{q.data?.data.map((u) => <tr key={u.user_id}><td>{u.user_id}</td><td>{u.email}</td><td>{u.role}</td><td>{u.is_active ? "yes" : "no"}</td>
          <td>{u.last_login_at ? new Date(u.last_login_at).toLocaleString("en-IN") : "—"}</td>
          <td><button className="btn btn-ghost" onClick={() => patch.mutate({ id: u.user_id, role: u.role === "admin" ? "user" : "admin" })}>{u.role === "admin" ? "Make user" : "Make admin"}</button>
            <button className="btn btn-ghost" onClick={() => patch.mutate({ id: u.user_id, is_active: !u.is_active })}>{u.is_active ? "Deactivate" : "Activate"}</button></td></tr>)}</tbody></table></div>
    </Card>
  );
}
