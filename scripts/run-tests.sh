#!/usr/bin/env bash
# Start a throwaway WireMock container, run the C tests against it, remove it.
set -euo pipefail

PORT="${WIREMOCK_PORT:-8089}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
URL="http://localhost:$PORT"

"$ROOT/scripts/wiremock.sh" blank "$PORT"
trap '"$ROOT/scripts/wiremock.sh" stop "$PORT"' EXIT

for _ in $(seq 1 150); do
    if curl -fs --noproxy '*' "$URL/__admin/health" >/dev/null 2>&1; then
        "$ROOT/build/test_hub" "$URL"
        exit $?
    fi
    sleep 0.2
done

echo "WireMock did not start; try: docker logs pocket-wiremock-$PORT" >&2
exit 1
