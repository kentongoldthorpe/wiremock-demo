# pocket-term: a tiny terminal chat client for escape-room pocket devices.
#
#   make          build the app            -> build/pocket
#   make mock     run WireMock as a fake hub on :8080 (demo stubs)
#   make run      run the app against the fake hub
#   make test     start a throwaway WireMock and run the C tests against it

CC      ?= cc
CFLAGS  ?= -O2 -g
CFLAGS  += -std=c11 -Wall -Wextra -D_DEFAULT_SOURCE
# cJSON is vendored in src/ (cJSON.c + cJSON.h), so it is compiled in, not linked.
HUB_SRC  = src/hub.c src/cJSON.c
HUB_HDR  = src/hub.h src/cJSON.h
LIBS_HUB = $(shell pkg-config --libs libcurl) -lm
LIBS_UI  = $(shell pkg-config --libs ncursesw) -lpthread

all: build/pocket

build/pocket: src/main.c $(HUB_SRC) $(HUB_HDR) | build
	$(CC) $(CFLAGS) -o $@ src/main.c $(HUB_SRC) $(LIBS_HUB) $(LIBS_UI)

build/test_hub: tests/test_hub.c $(HUB_SRC) $(HUB_HDR) | build
	$(CC) $(CFLAGS) -Isrc -o $@ tests/test_hub.c $(HUB_SRC) $(LIBS_HUB)

build:
	mkdir -p build

mock:
	scripts/wiremock.sh demo

run: build/pocket
	build/pocket

test: build/test_hub
	scripts/run-tests.sh

clean:
	rm -rf build

.PHONY: all mock run test clean
