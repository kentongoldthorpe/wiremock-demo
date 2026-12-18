# wiremock-demo

Record a real API through WireMock, then turn the recording into stubs that
match on the request's shape plus a few chosen values.

Needs `docker` and Python 3.9 or later. No packages to install.

## Run it

```bash
docker compose up -d
```

```bash
./mockpipe.py run specs/noaa.json -- ./noaa.sh -y 38.8 -x -77.0
```

`run` executes the command with `NOAA_BASE_URL` pointing at WireMock, which
forwards to the real API and records. The recording then goes through the
stages below. Each is also a subcommand that reads and writes WireMock's
`{"mappings": [...]}` JSON, so they can be piped by hand:

```bash
./mockpipe.py stop | ./mockpipe.py validate specs/noaa.json | ./mockpipe.py guard specs/noaa.json | ./mockpipe.py rewrite specs/noaa.json | ./mockpipe.py load
```

| Stage | What it does |
| --- | --- |
| `start`, `stop` | Start and stop WireMock's own recorder. |
| `validate` | Rejects calls the spec does not list, unexpected statuses, and responses that do not fit the endpoint's schema. |
| `guard` | Rejects the recording if a secret's value appears in it. |
| `rewrite` | Loosens request matching to shell plus pinned values; points the real base URL at the mock; keeps only the listed response headers. |
| `load` | Writes one file per stub to `wiremock/mappings` and reloads WireMock. |

The stages are plain functions in `mockpipe.py`. Test them with:

```bash
python3 -m unittest
```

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
./mockpipe.py schema < golden/noaa/points.json > specs/noaa/points.response.schema.json
```
