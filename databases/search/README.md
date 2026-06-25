# Search: OpenSearch (primary) and Elasticsearch (comparison)

**Why a search engine at all?** PostgreSQL `pg_trgm` (the MVP, always available) already handles partial
matches and small typos for a few hundred commodities. A search engine adds analysers (edge n-grams for
autocomplete, ASCII folding), fuzzy matching with edit distance, synonym/alias fields and relevance scoring
that combines text score with popularity (`market_count`). This module measures whether that is worth running
another service.

| File | Purpose |
|---|---|
| `commodities_index.json`, `markets_index.json` | Index settings + mappings (edge n-gram autocomplete analyser) |
| `sync_index.py` | PostgreSQL → index rebuild; blue/green via alias swap so search never sees a half-built index |
| `compare_search.py` | Latency (p50/p95) and top-1 accuracy: pg_trgm vs OpenSearch vs Elasticsearch |

## Run

```bash
docker compose --profile search up -d opensearch                 # :9200
python databases/search/sync_index.py --url http://localhost:9200
export OPENSEARCH_URL=http://localhost:9200                       # API now uses OpenSearch, falls back to PostgreSQL
docker compose --profile search-compare up -d elasticsearch       # :9201
python databases/search/sync_index.py --url http://localhost:9201
python databases/search/compare_search.py --queries databases/search/queries.json \
       --opensearch http://localhost:9200 --elasticsearch http://localhost:9201
```

`queries.json` should come from real searches (e.g. the most frequent queries in API logs), with the commodity
each one should find. Record results in `benchmarks/results/` together with the output's host details.

## Integration and failure behaviour

The API (`backend/pdd_api/search.py`) queries OpenSearch only when `OPENSEARCH_URL` is set. On any error or
timeout (1.5 s) it switches to PostgreSQL for 60 seconds, so the search box keeps working if the cluster is down.

## OpenSearch vs Elasticsearch

The mappings and queries above use the shared API subset, so the same files work on both. Differences that
matter for this project: licensing (OpenSearch is Apache 2.0; Elasticsearch is under Elastic's licences),
default security (Elasticsearch 8 enables TLS/auth by default — disabled in the local profile only), and
managed offerings (Amazon OpenSearch Service vs Elastic Cloud).

**Verification status:** index files and scripts have not yet been run against live OpenSearch/Elasticsearch
instances; the PostgreSQL fallback path is covered by the API test suite.
