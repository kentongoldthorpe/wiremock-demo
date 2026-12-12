#!/usr/bin/env bash
# Start a throwaway WireMock, run the C tests against it, shut it down.
set -euo pipefail

PORT="${WIREMOCK_PORT:-8089}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
URL="http://localhost:$PORT"

"$ROOT/scripts/wiremock.sh" blank "$PORT" >"$ROOT/build/wiremock-test.log" 2>&1 &
WM_PID=$!
trap 'kill "$WM_PID" 2>/dev/null || true' EXIT

for _ in $(seq 1 100); do
    if curl -fs --noproxy '*' "$URL/__admin/health" >/dev/null 2>&1; then
        "$ROOT/build/test_hub" "$URL"
        exit $?
    fi
    if ! kill -0 "$WM_PID" 2>/dev/null; then
        break
    fi
    sleep 0.2
done

echo "WireMock did not start; see build/wiremock-test.log" >&2
exit 1
