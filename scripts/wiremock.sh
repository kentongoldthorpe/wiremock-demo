#!/usr/bin/env bash
# Run WireMock standalone, downloading the jar on first use.
#
#   scripts/wiremock.sh demo           fake hub on :8080 using wiremock/mappings
#   scripts/wiremock.sh blank <port>   empty WireMock (the tests fill it in)
set -euo pipefail

VERSION=3.13.2
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
JAR="$ROOT/.wiremock/wiremock-standalone-$VERSION.jar"

if [ ! -f "$JAR" ]; then
    mkdir -p "$ROOT/.wiremock"
    echo "downloading WireMock $VERSION..." >&2
    curl -fsSL -o "$JAR.part" \
        "https://repo1.maven.org/maven2/org/wiremock/wiremock-standalone/$VERSION/wiremock-standalone-$VERSION.jar"
    mv "$JAR.part" "$JAR"
fi

case "${1:-demo}" in
demo)
    # --root-dir: WireMock loads every *.json under <root-dir>/mappings at startup
    # --verbose:  print each request and which stub (if any) matched it
    exec java -jar "$JAR" --port 8080 --root-dir "$ROOT/wiremock" --verbose
    ;;
blank)
    mkdir -p "$ROOT/build/wiremock-blank"
    exec java -jar "$JAR" --port "${2:-8089}" --root-dir "$ROOT/build/wiremock-blank"
    ;;
*)
    echo "usage: $0 [demo | blank <port>]" >&2
    exit 2
    ;;
esac
