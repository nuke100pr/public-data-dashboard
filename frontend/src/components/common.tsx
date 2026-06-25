import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { api, ApiError, fmtDate, type Envelope, type Meta } from "../services/api";

export function useDatasetMeta() {
  return useQuery({
    queryKey: ["dataset-meta"],
    queryFn: () => api.get<Envelope<unknown>>("/datasets"),
    select: (r) => r.meta,
    staleTime: 60_000,
  });
}

export function FreshnessBadge({ meta }: { meta?: Meta }) {
  if (!meta?.last_reported_date) return <span className="badge badge-muted">No data loaded yet</span>;
  return (
    <span className={`badge ${meta.is_stale ? "badge-warn" : "badge-ok"}`}
          title={`Last ingestion: ${meta.last_ingested_at ? new Date(meta.last_ingested_at).toLocaleString("en-IN") : "—"}`}>
      Latest reported date: {fmtDate(meta.last_reported_date)}{meta.is_stale ? " · updates are delayed" : ""}
    </span>
  );
}

export function SourcePanel({ meta, extra }: { meta?: Meta; extra?: ReactNode }) {
  if (!meta) return null;
  return (
    <aside className="source-panel" aria-label="Data source">
      <h3>About this data</h3>
      <p className="notice">{meta.notice}</p>
      <dl>
        <dt>Source</dt><dd>{meta.source}</dd>
        <dt>Dataset</dt><dd>{meta.dataset_url ? <a href={meta.dataset_url} target="_blank" rel="noreferrer">{meta.dataset}</a> : meta.dataset}</dd>
        <dt>Licence</dt><dd>{meta.licence_url ? <a href={meta.licence_url} target="_blank" rel="noreferrer">{meta.licence}</a> : meta.licence}</dd>
        <dt>Units</dt><dd>{meta.price_unit}</dd>
        <dt>Last reported date</dt><dd>{fmtDate(meta.last_reported_date ?? null)}</dd>
        <dt>Last ingestion</dt><dd>{meta.last_ingested_at ? new Date(meta.last_ingested_at).toLocaleString("en-IN") : "—"}</dd>
        <dt>Dataset version</dt><dd>{meta.dataset_version_id ?? "—"}</dd>
      </dl>
      {meta.limitations && <p className="limitations"><strong>Limitations: </strong>{meta.limitations}</p>}
      {extra}
    </aside>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <div className="loading" role="status">{label}</div>;
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof ApiError ? error.message : error instanceof Error ? error.message : "Something went wrong";
  return <div className="error" role="alert">{msg}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Card({ title, children, actions }: { title?: ReactNode; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="card">
      {(title || actions) && <header className="card-head">{title && <h2>{title}</h2>}<div>{actions}</div></header>}
      {children}
    </section>
  );
}

export function NotReported() {
  return <span className="not-reported" title="No report for this period — not zero">not reported</span>;
}
