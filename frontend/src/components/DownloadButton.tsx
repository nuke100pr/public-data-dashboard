import { useState } from "react";
import { api, ApiError } from "../services/api";
import type { Selection } from "../filters/useSelection";

interface ExportJob { export_id: string; status: string; row_count: number | null; note: string | null; download_url: string | null }

export function DownloadButton({ sel }: { sel: Selection }) {
  const [format, setFormat] = useState<"csv" | "json" | "parquet">("csv");
  const [state, setState] = useState<{ busy: boolean; msg?: string; url?: string }>({ busy: false });
  if (!sel.commodity) return null;
  const start = async () => {
    setState({ busy: true, msg: "Preparing file…" });
    try {
      const { data } = await api.post<{ data: ExportJob }>("/exports", {
        format, commodity_id: sel.commodity, date_from: sel.from, date_to: sel.to,
        state_id: sel.state, district_id: sel.district, market_ids: sel.markets.length ? sel.markets : undefined,
      });
      let job = data;
      for (let i = 0; i < 60 && (job.status === "queued" || job.status === "running"); i++) {
        await new Promise((r) => setTimeout(r, 1000));
        job = (await api.get<{ data: ExportJob }>(`/exports/${job.export_id}`)).data;
      }
      if (job.status === "ready" && job.download_url) {
        setState({ busy: false, url: job.download_url, msg: `${job.row_count?.toLocaleString("en-IN")} rows ready${job.note ? ` (${job.note})` : ""}.` });
        window.location.assign(job.download_url);
      } else setState({ busy: false, msg: job.note ?? `Export ${job.status}` });
    } catch (e) {
      setState({ busy: false, msg: e instanceof ApiError ? e.message : "Export failed" });
    }
  };
  return (
    <div className="download">
      <select aria-label="File format" value={format} onChange={(e) => setFormat(e.target.value as typeof format)}>
        <option value="csv">CSV</option><option value="json">JSON</option><option value="parquet">Parquet</option>
      </select>
      <button className="btn" onClick={start} disabled={state.busy}>{state.busy ? "Preparing…" : "Download data"}</button>
      {state.msg && <span className="muted small">{state.msg} {state.url && <a href={state.url}>Download again</a>}</span>}
      <p className="muted small">ZIP with the data, a data dictionary and source/licence details. Empty cells mean “not reported”.</p>
    </div>
  );
}
