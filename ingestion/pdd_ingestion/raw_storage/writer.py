"""Raw layer writer: stores source payloads unmodified and registers them in raw_files.

Layout: source=<src>/dataset=<code>/ingest_date=<YYYY-MM-DD>/run_id=<id>/<partition>/<name>.gz
* gzip with mtime=0, so identical input gives identical bytes.
* sha256 is computed over the UNCOMPRESSED source bytes (what the API sent).
* (dataset_id, sha256) is unique: an identical payload is recorded as 'duplicate' and not reprocessed.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg
from pdd_core.storage import ObjectExistsError, ObjectStore


@dataclass
class RawFileRecord:
    raw_file_id: int
    object_uri: str
    is_duplicate: bool


def gzip_bytes(data: bytes) -> bytes:
    return gzip.compress(data, compresslevel=6, mtime=0)


class RawWriter:
    def __init__(self, store: ObjectStore, conn: psycopg.Connection, *, source_code: str, dataset_code: str,
                 dataset_id: int, run_id: int):
        self.store, self.conn = store, conn
        self.source_code, self.dataset_code = source_code, dataset_code
        self.dataset_id, self.run_id = dataset_id, run_id
        self.ingest_date = datetime.now(UTC).date().isoformat()
        self.manifest: list[dict[str, Any]] = []

    def _prefix(self) -> str:
        return (f"source={self.source_code}/dataset={self.dataset_code}/"
                f"ingest_date={self.ingest_date}/run_id={self.run_id}")

    def write(self, body: bytes, *, name: str, partition: str, file_format: str, request_url: str,
              request_params: dict[str, Any], http_status: int | None, record_count: int | None) -> RawFileRecord:
        digest = hashlib.sha256(body).digest()
        key = f"{self._prefix()}/{partition}/{name}.gz"
        existing = self.conn.execute("SELECT raw_file_id, object_uri FROM raw_files WHERE dataset_id = %s AND sha256 = %s",
                                     (self.dataset_id, digest)).fetchone()
        if existing:
            # Identical payload already captured: keep lineage pointing at the first capture.
            self.manifest.append({"name": name, "duplicate_of": existing["object_uri"], "sha256": digest.hex()})
            return RawFileRecord(existing["raw_file_id"], existing["object_uri"], True)
        compressed = gzip_bytes(body)
        try:
            uri = self.store.put(key, compressed, overwrite=False)
        except ObjectExistsError:
            uri = self.store.uri(key)   # crashed earlier after upload but before DB insert: object is identical
            if hashlib.sha256(gzip.decompress(self.store.get(key))).digest() != digest:
                raise
        row = self.conn.execute(
            """INSERT INTO raw_files (run_id, dataset_id, object_uri, request_url, request_params, http_status,
                                      file_format, compression, byte_size, sha256, record_count, retrieved_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, 'gzip', %s, %s, %s, now())
               RETURNING raw_file_id""",
            (self.run_id, self.dataset_id, uri, request_url, json.dumps(request_params), http_status, file_format,
             len(body), digest, record_count),
        ).fetchone()
        assert row is not None
        self.manifest.append({"name": name, "uri": uri, "sha256": digest.hex(), "bytes": len(body),
                              "records": record_count})
        return RawFileRecord(int(row["raw_file_id"]), uri, False)

    def write_manifest(self, extra: dict[str, Any]) -> str:
        doc = {"run_id": self.run_id, "dataset": self.dataset_code, "files": self.manifest, **extra}
        return self.store.put(f"{self._prefix()}/_manifest.json",
                              json.dumps(doc, indent=2, default=str).encode(), overwrite=True)


def read_raw(store: ObjectStore, uri: str) -> bytes:
    data = store.get(store.key_from_uri(uri))
    return gzip.decompress(data) if uri.endswith(".gz") else data
