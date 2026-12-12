# pocket-term: a tiny terminal chat client for escape-room pocket devices.
#
#   make          build the app            -> build/pocket
#   make mock     run WireMock as a fake hub on :8080 (demo stubs)
#   make run      run the app against the fake hub
#   make test     start a throwaway WireMock and run the C tests against it

CC      ?= cc
CFLAGS  ?= -O2 -g
CFLAGS  += -std=c11 -Wall -Wextra -D_DEFAULT_SOURCE
LIBS_HUB = $(shell pkg-config --libs libcurl libcjson)
LIBS_UI  = $(shell pkg-config --libs ncursesw) -lpthread

all: build/pocket

build/pocket: src/main.c src/hub.c src/hub.h | build
	$(CC) $(CFLAGS) -o $@ src/main.c src/hub.c $(LIBS_HUB) $(LIBS_UI)

build/test_hub: tests/test_hub.c src/hub.c src/hub.h | build
	$(CC) $(CFLAGS) -Isrc -o $@ tests/test_hub.c src/hub.c $(LIBS_HUB)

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
