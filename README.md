# wiremock-demo

Record a real API through WireMock, then turn the recording into stubs that
match on the request's shape plus a few chosen values.

Needs `docker`, `curl` and `jq`.

## Run it

```bash
docker compose up -d
```

```bash
bin/mockpipe specs/noaa.json -- ./noaa.sh -y 38.8 -x -77.0
```

`mockpipe` runs the command with `NOAA_BASE_URL` pointing at WireMock, which
forwards to the real API and records. The recording then goes through:

```
mock-record stop | mock-validate | mock-guard | mock-rewrite | mock-load
```

| Stage | What it does |
| --- | --- |
| `mock-record` | Starts and stops WireMock's own recorder. |
| `mock-validate` | Rejects calls the spec does not list, unexpected statuses, and responses that do not fit the endpoint's schema. |
| `mock-guard` | Rejects the recording if a secret's value appears in it. |
| `mock-rewrite` | Loosens request matching to shell plus pinned values; points the real base URL at the mock; keeps only the listed response headers. |
| `mock-load` | Writes one file per stub to `wiremock/mappings` and reloads WireMock. |

Each stage reads and writes WireMock's `{"mappings": [...]}` JSON, so any of
them can be run alone on a saved recording.

## The spec

One file per API in `specs/`:

- `baseUrl`: the real API. `baseUrlEnv`: the variable the client reads it from.
- `captureHeaders`: request headers a stub must match exactly.
- `keepResponseHeaders`: response headers a stub replays.
- `secretEnv`: names of environment variables holding secrets.
- `endpoints[]`:
  - `method`, `urlPathTemplate`: which recorded calls belong to it.
  - `pin`: values a stub must match exactly, taken from the recording:
    `pathParameters`, `queryParameters` (names) and `body` (`$.a.b` paths).
    Everything else only has to have the same shape.
  - `expectStatus`, `responseSchema`: what a valid recording looks like.
  - `set`: `{ "path": "$.a.b", "to": value }` overrides for response values.

Make a response schema from a sample, then review it:

```bash
bin/mock-schema < golden/noaa/points.json > specs/noaa/points.response.schema.json
```
