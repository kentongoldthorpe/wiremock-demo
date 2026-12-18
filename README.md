# wiremock-demo

Record a real API through WireMock, then turn the recording into stubs that
match on the request's shape plus a few chosen values.

Needs `docker` and Python 3.9 or later. No packages to install.

## Run it

```bash
docker compose up -d
```

```bash
python3 -m mockpipe run specs/noaa.json -- ./noaa.sh -y 38.8 -x -77.0
```

`run` executes the command with `NOAA_BASE_URL` pointing at WireMock, which
forwards to the real API and records. The recording is then validated, checked
for secrets, rewritten into stubs and loaded into `wiremock/mappings`.

Each stage is also a subcommand reading stdin and writing stdout:

```bash
python3 -m mockpipe stop | python3 -m mockpipe validate specs/noaa.json | python3 -m mockpipe guard specs/noaa.json | python3 -m mockpipe rewrite specs/noaa.json | python3 -m mockpipe load
```

## How it is built

| Part | What it is |
| --- | --- |
| `contracts/README.md` | The specification: documents, stages, problem codes, ports. |
| `contracts/*.schema.json` | Schemas for the spec, the recording and the stubs. |
| `contracts/fixtures/` | Input and expected output for every stage. Any implementation must pass these. |
| `mockpipe/core.py` | The pure stages and the schema checker. |
| `mockpipe/ports.py` | The interfaces the pipeline needs from outside. |
| `mockpipe/pipeline.py` | The record-to-stubs use case, written against the ports. |
| `mockpipe/adapters/` | WireMock, the local machine, and the command line. |
| `specs/` | One spec per API. |

Run the tests with:

```bash
python3 -m unittest
```

Make a response schema from a sample, then review it:

```bash
python3 -m mockpipe schema < golden/noaa/points.json > specs/noaa/points.response.schema.json
```
