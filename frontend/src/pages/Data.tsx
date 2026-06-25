import { useQuery } from "@tanstack/react-query";
import { Card, ErrorBox, FreshnessBadge, Loading } from "../components/common";
import { api, fmtDate, type Envelope } from "../services/api";

interface Metadata { dataset_id: number; title: string; description: string; original_url: string; organisation: string;
  licence_name: string; licence_url: string; coverage_notes: string; limitations: string; last_reported_date: string | null;
  last_ingested_at: string | null; publication_frequency: string;
  coverage: { first_reported_date: string | null; last_reported_date: string | null; commodities: number; market_commodity_days: number | null };
  markets_reporting: number;
  recent_versions: { dataset_version_id: number; status: string; min_arrival_date: string; max_arrival_date: string; rows_inserted: number; rows_updated: number; rows_unchanged: number; published_at: string | null }[];
  last_quality_report: { records_received: number; records_accepted: number; records_corrected: number; records_flagged: number; records_rejected: number; rule_counts: Record<string, number>; created_at: string } | null;
  data_dictionary: { field: string; type: string; description: string }[]; aggregation_methods: Record<string, string> }

export function Data() {
  const list = useQuery({ queryKey: ["datasets"], queryFn: () => api.get<Envelope<{ dataset_id: number }[]>>("/datasets") });
  const id = list.data?.data[0]?.dataset_id;
  const q = useQuery({ queryKey: ["dataset-metadata", id], enabled: !!id, queryFn: () => api.get<Envelope<Metadata>>(`/datasets/${id}/metadata`) });
  const d = q.data?.data;
  return (
    <div className="page">
      <h1>Data &amp; sources</h1>
      {(list.isLoading || q.isLoading) && <Loading />}<ErrorBox error={list.error ?? q.error} />
      {d && (<>
        <Card title={d.title}>
          <FreshnessBadge meta={q.data?.meta} />
          <p>{d.description}</p>
          <dl className="kv">
            <dt>Published by</dt><dd>{d.organisation}</dd>
            <dt>Original dataset</dt><dd><a href={d.original_url} target="_blank" rel="noreferrer">{d.original_url}</a></dd>
            <dt>Licence</dt><dd><a href={d.licence_url} target="_blank" rel="noreferrer">{d.licence_name}</a></dd>
            <dt>Update frequency</dt><dd>{d.publication_frequency}</dd>
            <dt>Coverage here</dt><dd>{fmtDate(d.coverage?.first_reported_date)} – {fmtDate(d.coverage?.last_reported_date)} · {d.coverage?.commodities ?? 0} commodities · {d.markets_reporting} markets</dd>
            <dt>Last ingestion</dt><dd>{d.last_ingested_at ? new Date(d.last_ingested_at).toLocaleString("en-IN") : "—"}</dd>
          </dl>
          <p><strong>Coverage: </strong>{d.coverage_notes}</p>
          <p className="limitations"><strong>Limitations: </strong>{d.limitations}</p>
        </Card>
        <div className="grid-2">
          <Card title="Data dictionary">
            <div className="table-wrap"><table><thead><tr><th>Field</th><th>Type</th><th>Meaning</th></tr></thead>
              <tbody>{d.data_dictionary.map((f) => <tr key={f.field}><td><code>{f.field}</code></td><td>{f.type}</td><td>{f.description}</td></tr>)}</tbody></table></div>
          </Card>
          <Card title="How figures are calculated">
            <dl className="kv">{Object.entries(d.aggregation_methods).map(([k, v]) => <><dt key={`${k}-t`}>{k}</dt><dd key={`${k}-d`}>{v}</dd></>)}</dl>
            <p className="muted small">Raw source files are kept unchanged. Values are never invented: zero or negative prices are rejected, missing prices stay empty.</p>
          </Card>
        </div>
        <div className="grid-2">
          <Card title="Latest data-quality report">
            {!d.last_quality_report ? <p className="muted">No ingestion has run yet.</p> : (<>
              <p className="muted small">{new Date(d.last_quality_report.created_at).toLocaleString("en-IN")}</p>
              <div className="stat-grid">
                {(["records_received", "records_accepted", "records_corrected", "records_flagged", "records_rejected"] as const).map((k) =>
                  <div className="stat" key={k}><span className="stat-label">{k.replace("records_", "")}</span><span className="stat-value">{d.last_quality_report![k].toLocaleString("en-IN")}</span></div>)}
              </div>
              <table><tbody>{Object.entries(d.last_quality_report.rule_counts).map(([r, n]) => <tr key={r}><td><code>{r}</code></td><td>{n}</td></tr>)}</tbody></table>
            </>)}
          </Card>
          <Card title="Dataset versions">
            <div className="table-wrap"><table><thead><tr><th>Version</th><th>Status</th><th>Dates</th><th>New</th><th>Revised</th><th>Unchanged</th></tr></thead>
              <tbody>{d.recent_versions.map((v) => <tr key={v.dataset_version_id}><td>{v.dataset_version_id}</td><td>{v.status}</td>
                <td>{fmtDate(v.min_arrival_date)} – {fmtDate(v.max_arrival_date)}</td><td>{v.rows_inserted}</td><td>{v.rows_updated}</td><td>{v.rows_unchanged}</td></tr>)}</tbody></table></div>
          </Card>
        </div>
        <Card title="API"><p>All data is available through a documented REST API: <a href="/api/v1/docs">/api/v1/docs</a>. Please attribute the original source when reusing the data.</p></Card>
      </>)}
    </div>
  );
}
