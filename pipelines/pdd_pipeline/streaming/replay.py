"""SIMULATED event source: replays already-ingested price records as a stream of JSON micro-batch files.

The public dataset is published daily, so there is no live feed to stream. This replayer exists only to
demonstrate streaming concepts. Every event carries "is_simulated": true and the sink writes only to the
pdd_sim schema.

Optional disorder for teaching: a fraction of events is delayed into later files (late arrivals) and a
fraction is emitted twice (duplicates), so watermarks and dedupe have something to do.
"""
from __future__ import annotations

import argparse
import json
import random
import time
from datetime import UTC, datetime
from pathlib import Path

from pdd_core.db import connect


def load_events(start: str, end: str, commodity_id: int | None = None) -> list[dict]:
    conn = connect(autocommit=True)
    try:
        rows = conn.execute(
            """SELECT mp.price_id, mp.arrival_date, mp.commodity_id, di.state_id, mp.market_id, mp.modal_price
               FROM market_prices mp JOIN markets m USING (market_id) JOIN districts di USING (district_id)
               WHERE mp.arrival_date BETWEEN %s AND %s AND (%s::int IS NULL OR mp.commodity_id = %s)
               ORDER BY mp.arrival_date, mp.price_id""", (start, end, commodity_id, commodity_id)).fetchall()
    finally:
        conn.close()
    return [{"record_key": f"{r['price_id']}", "event_time": f"{r['arrival_date']}T00:00:00Z",
             "commodity_id": r["commodity_id"], "state_id": r["state_id"], "market_id": r["market_id"],
             "modal_price": float(r["modal_price"]) if r["modal_price"] is not None else None,
             "is_simulated": True} for r in rows]


def replay(events: list[dict], landing: Path, batch_size: int = 500, late_fraction: float = 0.0,
           duplicate_fraction: float = 0.0, sleep_seconds: float = 0.0, seed: int = 7) -> int:
    rng = random.Random(seed)
    landing.mkdir(parents=True, exist_ok=True)
    queue = list(events)
    delayed: list[tuple[int, dict]] = []
    batches = [queue[i:i + batch_size] for i in range(0, len(queue), batch_size)]
    written = 0
    for b, batch in enumerate(batches):
        out = [e for (due, e) in delayed if due <= b]
        delayed = [(due, e) for (due, e) in delayed if due > b]
        for e in batch:
            if rng.random() < late_fraction:
                delayed.append((b + rng.randint(1, 3), e))
                continue
            out.append(e)
            if rng.random() < duplicate_fraction:
                out.append(dict(e))
        stamp = datetime.now(UTC).isoformat()
        name = landing / f"batch-{b:06d}.json"
        tmp = name.with_suffix(".tmp")
        tmp.write_text("\n".join(json.dumps({**e, "replayed_at": stamp}) for e in out))
        tmp.rename(name)  # atomic: the file source never sees half-written files
        written += len(out)
        if sleep_seconds:
            time.sleep(sleep_seconds)
    if delayed:
        name = landing / f"batch-{len(batches):06d}.json"
        name.write_text("\n".join(json.dumps(e) for _, e in delayed))
        written += len(delayed)
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description="Replay stored records as SIMULATED stream files")
    ap.add_argument("--from", dest="start", required=True)
    ap.add_argument("--to", dest="end", required=True)
    ap.add_argument("--landing", default="/tmp/pdd/stream/landing")
    ap.add_argument("--commodity-id", type=int)
    ap.add_argument("--batch-size", type=int, default=500)
    ap.add_argument("--late-fraction", type=float, default=0.05)
    ap.add_argument("--duplicate-fraction", type=float, default=0.02)
    ap.add_argument("--sleep", type=float, default=2.0)
    a = ap.parse_args()
    n = replay(load_events(a.start, a.end, a.commodity_id), Path(a.landing), a.batch_size, a.late_fraction,
               a.duplicate_fraction, a.sleep)
    print(f"replayed {n} SIMULATED events into {a.landing}")


if __name__ == "__main__":
    main()
