#!/usr/bin/env bash
# Run WireMock in a Docker container (official image: wiremock/wiremock).
#
#   scripts/wiremock.sh demo               fake hub on :8080 using wiremock/mappings (foreground)
#   scripts/wiremock.sh blank <port>       empty WireMock in the background (the tests fill it in)
#   scripts/wiremock.sh stop <port>        stop the background one
set -euo pipefail

IMAGE=wiremock/wiremock:3.13.2
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

case "${1:-demo}" in
demo)
    # -p 8080:8080   publish the container's port 8080 on this machine
    # -v ...         mount our stub files where the image expects them: WireMock
    #                loads every *.json under /home/wiremock/mappings at startup
    # --rm           delete the container when it stops
    # --verbose      (a WireMock flag) print each request and which stub matched
    exec docker run --rm --name pocket-hub \
        -p 8080:8080 \
        -v "$ROOT/wiremock:/home/wiremock" \
        "$IMAGE" --verbose
    ;;
blank)
    PORT="${2:-8089}"
    docker rm -f "pocket-wiremock-$PORT" >/dev/null 2>&1 || true
    docker run --rm -d --name "pocket-wiremock-$PORT" -p "$PORT:8080" "$IMAGE" >/dev/null
    ;;
stop)
    docker rm -f "pocket-wiremock-${2:-8089}" >/dev/null 2>&1 || true
    ;;
*)
    echo "usage: $0 [demo | blank <port> | stop <port>]" >&2
    exit 2
    ;;
esac
