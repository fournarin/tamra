#!/usr/bin/env bash
# Upload every document in data/corpus/ through the public API and wait until
# each is indexed. Uses the same route a user's upload takes (record 011).
#
#   bash scripts/seed-corpus.sh [http://localhost:8000]

set -euo pipefail
api="${1:-http://localhost:8000}"
cd "$(dirname "$0")/.."

for f in data/corpus/*.md; do
  # The provenance table is not a corpus document.
  [ "$(basename "$f")" = "SOURCES.md" ] && continue
  printf 'upload  %s\n' "$f"
  curl --fail --silent --show-error -X POST "$api/api/v1/documents" \
    -H "Content-Type: text/markdown" \
    -H "X-Filename: $(basename "$f")" \
    --data-binary @"$f" >/dev/null
done

# The first ingest downloads the embedding model (about 220 MB) into the
# `models` volume, so the first run is the slow one.
for _ in $(seq 1 120); do
  listing=$(curl --fail --silent "$api/api/v1/documents?limit=100")
  # `|| true`: grep exits 1 on no match, which pipefail would turn into an exit.
  pending=$(printf '%s' "$listing" | { grep -o '"status":"pending"' || true; } | wc -l | tr -d ' ')
  failed=$(printf '%s' "$listing" | { grep -o '"status":"failed"' || true; } | wc -l | tr -d ' ')
  if [ "$failed" -gt 0 ]; then echo "an upload failed to ingest:"; echo "$listing"; exit 1; fi
  if [ "$pending" -eq 0 ]; then echo "all documents ready"; exit 0; fi
  sleep 5
done
echo "timed out waiting for ingestion"; exit 1
