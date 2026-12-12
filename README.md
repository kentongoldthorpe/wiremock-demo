# pocket-term

A tiny terminal chat client written in C, meant for low-spec "pocket hacker
devices" (think Raspberry Pi 3B+ with a small screen and a few keys) in a
hacker-themed escape room. Devices talk to a central **hub** over HTTP.

The hub doesn't exist yet. [WireMock](https://wiremock.org) pretends to be it,
which is also the point of this repo: learning WireMock by using it for real.

```
 neo@lobby                      3 online  LINK OK
* link established
<hub> welcome to the grid. the door is locked.
<trinity> anyone there? say 'help' if you're stuck
<neo> i need help please
<oracle> the code is taped under the red keyboard. hurry.
> _
```

## Quick start

Needs a C compiler, make, Docker (only for WireMock) and two libraries
(cJSON is bundled in `src/`):

```bash
sudo apt install build-essential pkg-config libcurl4-openssl-dev libncurses-dev
```

On a Mac, the Xcode command line tools (`xcode-select --install`) provide the
compiler, make, libcurl and ncurses; nothing else to install besides Docker.

Terminal 1 — the fake hub (pulls the `wiremock/wiremock` image the first time):

```bash
make mock
```

Terminal 2 — the app:

```bash
make run
```

Type a message and press Enter. Say something containing "help" and watch what
arrives. `/quit` or Ctrl-C exits. Stop WireMock in terminal 1 and the status
bar flips to `NO LINK`; start it again and the app reconnects.

Options: `build/pocket -u http://192.168.4.1:8080 -n trinity`
(or `POCKET_HUB` / `POCKET_HANDLE`).

Run the tests (starts and removes its own WireMock container on port 8089):

```bash
make test
```

## Layout

| Path | What |
|---|---|
| `src/hub.h`, `src/hub.c` | HTTP client for the hub. The API contract is documented at the top of `hub.h`. |
| `src/cJSON.c`, `src/cJSON.h` | Bundled [cJSON](https://github.com/DaveGamble/cJSON) 1.7.19 JSON parser (MIT, see `src/cJSON.LICENSE`). |
| `src/main.c` | ncurses UI plus a background thread that sends and polls. |
| `tests/test_hub.c` | Tests for `hub.c`; each one programs WireMock, then calls the real client. |
| `wiremock/mappings/` | Stub files that make WireMock act as a playable demo hub. |
| `scripts/` | Run WireMock in Docker, run the tests. |
| `docs/WIREMOCK.md` | **Start here to learn WireMock** — a walkthrough using this repo's files. |

## Footprint

About 11 MB of RAM and near-zero CPU while idle (one small HTTP poll per
second). No desktop environment needed; it runs on the bare Linux console.
