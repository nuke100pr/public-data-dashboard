import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

// The whole analysis selection lives in the URL, so every view is shareable and bookmarkable,
// and a saved dashboard is simply a stored selection.
export type Grain = "day" | "week" | "month";
export interface Selection {
  commodity?: number;
  state?: number;
  district?: number;
  markets: number[];
  from: string;
  to: string;
  grain: Grain;
}

const iso = (d: Date) => d.toISOString().slice(0, 10);
export const defaultRange = () => {
  const to = new Date();
  const from = new Date(to);
  from.setDate(from.getDate() - 180);
  return { from: iso(from), to: iso(to) };
};

export function useSelection() {
  const [params, setParams] = useSearchParams();
  const sel: Selection = useMemo(() => {
    const d = defaultRange();
    const num = (k: string) => (params.get(k) ? Number(params.get(k)) : undefined);
    return {
      commodity: num("commodity"),
      state: num("state"),
      district: num("district"),
      markets: (params.get("markets") ?? "").split(",").filter(Boolean).map(Number).slice(0, 5),
      from: params.get("from") ?? d.from,
      to: params.get("to") ?? d.to,
      grain: (params.get("grain") as Grain) ?? "week",
    };
  }, [params]);

  const update = useCallback((patch: Partial<Selection>) => {
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      Object.entries(patch).forEach(([k, v]) => {
        if (v === undefined || v === null || (Array.isArray(v) && v.length === 0)) next.delete(k);
        else next.set(k, Array.isArray(v) ? v.join(",") : String(v));
      });
      return next;
    }, { replace: true });
  }, [setParams]);

  return [sel, update] as const;
}

export function selectionToQuery(sel: Partial<Selection>): string {
  const p = new URLSearchParams();
  Object.entries(sel).forEach(([k, v]) => {
    if (v !== undefined && v !== null && !(Array.isArray(v) && v.length === 0)) p.set(k, Array.isArray(v) ? v.join(",") : String(v));
  });
  return p.toString();
}
