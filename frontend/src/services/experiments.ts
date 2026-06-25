// Anonymous A/B experiment client. Visitor id is random (no personal data) and kept in localStorage.
import { useEffect, useState } from "react";
import { request } from "./api";

function visitorId(): string {
  try {
    let id = localStorage.getItem("pdd_visitor");
    if (!id) { id = crypto.randomUUID(); localStorage.setItem("pdd_visitor", id); }
    return id;
  } catch {
    return crypto.randomUUID();   // storage blocked: per-page-view id (still anonymous)
  }
}

type EventType = "exposure" | "search_started" | "commodity_found" | "filter_used" | "download";

export function track(key: string, event_type: EventType, value_ms?: number) {
  request(`/experiments/${key}/events`, { method: "POST", body: JSON.stringify({ visitor_id: visitorId(), event_type, value_ms }) })
    .catch(() => undefined);   // telemetry must never break the page
}

export function useExperiment(key: string): { variant: string; running: boolean } {
  const [state, setState] = useState({ variant: "control", running: false });
  useEffect(() => {
    let alive = true;
    request<{ variant: string; running: boolean }>(`/experiments/${key}/assign`, { method: "POST", body: JSON.stringify({ visitor_id: visitorId() }) })
      .then((r) => { if (alive) { setState(r); if (r.running) track(key, "exposure"); } })
      .catch(() => undefined);
    return () => { alive = false; };
  }, [key]);
  return state;
}
